// gsm-sa: Discord -> in-game phone calls to CJ.
//
// The plugin connects to the companion app on 127.0.0.1 (see PROTOCOL.md), receives
// "play" requests, runs the call, and reports status and call updates back.
//   Shift+F9      toggle Discord calls on/off (key configurable in gsm-sa.ini)
//   Ctrl+Shift+T  local test call with test_call.wav (no companion needed)
#include "CallManager.h"
#include "Config.h"
#include "GameState.h"
#include "GxtText.h"
#include "IpcClient.h"
#include "Log.h"

#include "plugin.h"
#include "CHud.h"
#include "CTimer.h"
#include "extensions/Paths.h"
#include "nlohmann/json.hpp"

#include <windows.h>
#include <shellapi.h>

using namespace plugin;
using json = nlohmann::json;

namespace {

constexpr int kProtocolVersion = 1;
constexpr const char* kPluginVersion = "0.2.0";

bool KeyDown(int vk) { return (GetAsyncKeyState(vk) & 0x8000) != 0; }

std::wstring Utf8ToWide(const std::string& s) {
    if (s.empty()) return {};
    int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0);
    std::wstring w(n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), w.data(), n);
    return w;
}

class GsmSa {
public:
    GsmSa() {
        m_dir = paths::GetPluginDirPathW();
        if (!m_dir.empty() && (m_dir.back() == L'\\' || m_dir.back() == L'/')) m_dir.pop_back();
        m_iniPath = m_dir + L"\\gsm-sa.ini";
        gsm::log::Init(m_dir + L"\\gsm-sa.log");
        m_cfg.Load(m_iniPath);
        GSM_LOG("gsm-sa %s starting (enabled=%d, port=%d)", kPluginVersion, m_cfg.enabled, m_cfg.port);

        Events::initScriptsEvent += [this] { m_calls.ResetAfterLoad(); };
        Events::gameProcessEvent += [this] { Tick(); };
        Events::shutdownRwEvent += [this] {
            m_calls.Shutdown();
            m_audio.Shutdown();
            m_ipc.Stop();
        };
    }

private:
    std::wstring m_dir, m_iniPath;
    gsm::Config m_cfg;
    gsm::AudioPlayer m_audio;
    gsm::IpcClient m_ipc;
    gsm::CallManager m_calls{m_cfg, m_audio, [this](const std::string& id, const char* state, const char* reason,
                                                     uint32_t talkMs) { OnCallUpdate(id, state, reason, talkMs); }};
    bool m_started = false;
    bool m_companionLaunchTried = false;
    uint64_t m_firstTick = 0;
    bool m_toggleWasDown = false;
    bool m_testWasDown = false;
    int m_testCounter = 0;
    std::string m_lastStatus;
    uint32_t m_lastStatusTick = 0;
    char m_toggleText[96] = {};

    void Tick() {
        if (!m_started) {  // first frame, not in DllMain
            m_started = true;
            m_audio.Init(m_dir, m_cfg.voiceVolume, m_cfg.ringVolume);
            m_ipc.Start(m_cfg.port);
        }
        MaybeStartCompanion();
        HandleKeys();
        HandleMessages();
        m_calls.Tick();
        SendStatus(false);
    }

    // ---- companion auto-start ------------------------------------------------------------
    // Once per game session: if nothing answers on the port a few seconds after start-up,
    // launch the companion minimized (it quits by itself after the game closes).
    void MaybeStartCompanion() {
        if (m_companionLaunchTried || !m_cfg.companionAutoStart || m_cfg.companionCommand.empty()) return;
        if (m_firstTick == 0) m_firstTick = GetTickCount64();
        if (m_ipc.Connected()) {
            m_companionLaunchTried = true;  // already running
            return;
        }
        if (GetTickCount64() - m_firstTick < 4000) return;
        m_companionLaunchTried = true;
        const std::wstring& cmd = m_cfg.companionCommand;
        std::wstring workDir = cmd.substr(0, cmd.find_last_of(L"\\/"));
        auto result = reinterpret_cast<INT_PTR>(ShellExecuteW(nullptr, L"open", cmd.c_str(), m_cfg.companionArgs.c_str(),
                                                              workDir.c_str(), SW_SHOWMINNOACTIVE));
        GSM_LOG("companion auto-start %s (code %d)", result > 32 ? "launched" : "FAILED", static_cast<int>(result));
    }

    // ---- keys ---------------------------------------------------------------------------
    void HandleKeys() {
        bool toggle = KeyDown(VK_SHIFT) && KeyDown(m_cfg.toggleKey) && !KeyDown(VK_CONTROL);
        if (toggle && !m_toggleWasDown && gsm::game::InGame()) SetEnabled(!m_cfg.enabled);
        m_toggleWasDown = toggle;

        bool test = KeyDown(VK_CONTROL) && KeyDown(VK_SHIFT) && KeyDown('T');
        if (test && !m_testWasDown && gsm::game::InGame()) {
            gsm::CallRequest req;
            req.id = "test-" + std::to_string(++m_testCounter);
            req.wavPath = m_dir + L"\\test_call.wav";
            req.callerGxt = gsm::Utf8ToGxt("Sweet");
            // source is compiled with /utf-8, so plain literals are UTF-8
            req.fallbackText = "Ey CJ, ¿qué pasa? This is a test call from Discord. "
                               "If you can hear me and read this, the phone works. Grove Street for life!";
            m_calls.Enqueue(std::move(req));
        }
        m_testWasDown = test;
    }

    void SetEnabled(bool on) {
        m_cfg.enabled = on;
        WritePrivateProfileStringW(L"General", L"Enabled", on ? L"1" : L"0", m_iniPath.c_str());
        std::snprintf(m_toggleText, sizeof(m_toggleText), "Discord calls: %s", on ? "~g~ON" : "~r~OFF");
        CHud::SetHelpMessage(m_toggleText, true, false, false);
        GSM_LOG("Discord calls %s", on ? "enabled" : "disabled");
        if (!on) m_calls.CancelPending();  // a call already in progress may finish
        SendStatus(true);
    }

    // ---- companion messages -------------------------------------------------------------
    void HandleMessages() {
        if (m_ipc.TakeJustConnected()) {
            m_ipc.Send(json{{"type", "hello"}, {"v", kProtocolVersion}, {"plugin", "gsm-sa"}, {"version", kPluginVersion}}.dump());
            SendStatus(true);
        }
        std::string line;
        while (m_ipc.Poll(line)) {
            json msg = json::parse(line, nullptr, false);
            if (msg.is_discarded() || !msg.is_object()) {
                GSM_LOG("ipc: ignoring malformed line");
                continue;
            }
            std::string type = msg.value("type", "");
            if (type == "play") OnPlay(msg);
            else if (type == "cancel") m_calls.Cancel(msg.value("id", ""));
            else if (type == "ping") m_ipc.Send(json{{"type", "pong"}}.dump());
        }
    }

    void OnPlay(const json& msg) {
        std::string id = msg.value("id", "");
        auto reject = [&](const char* why) {
            GSM_LOG("call %s: rejected (%s)", id.c_str(), why);
            m_ipc.Send(json{{"type", "update"}, {"id", id}, {"state", "ended"}, {"reason", "failed"}, {"detail", why}}.dump());
        };
        if (id.empty()) return;
        if (!m_cfg.enabled) return reject("mod_disabled");
        if (!gsm::game::InGame()) return reject("not_in_game");

        gsm::CallRequest req;
        req.id = id;
        req.wavPath = Utf8ToWide(msg.value("wav_path", ""));
        if (req.wavPath.empty() || GetFileAttributesW(req.wavPath.c_str()) == INVALID_FILE_ATTRIBUTES)
            return reject("wav_missing");
        req.callerGxt = gsm::Utf8ToGxt(msg.value("caller_label", "Unknown"));
        req.fallbackText = msg.value("text", "");
        req.deleteWavAfter = msg.value("delete_after", false);
        if (int64_t deadline = msg.value("deadline_ms", int64_t{0}); deadline > 0)
            req.deadlineTick = GetTickCount64() + static_cast<uint64_t>(deadline);
        if (msg.contains("subs") && msg["subs"].is_array()) {
            for (const auto& s : msg["subs"]) {
                if (!s.is_object()) continue;
                gsm::SubtitleChunk c;
                c.gxt = gsm::Utf8ToGxt(s.value("text", ""));
                c.startMs = s.value("start_ms", 0u);
                c.endMs = s.value("end_ms", 0u);
                if (!c.gxt.empty()) req.subs.push_back(std::move(c));
            }
        }
        m_calls.Enqueue(std::move(req));
        SendStatus(true);
    }

    void OnCallUpdate(const std::string& id, const char* state, const char* reason, uint32_t talkMs) {
        json u{{"type", "update"}, {"id", id}, {"state", state}};
        if (reason && *reason) u["reason"] = reason;
        if (std::string_view(state) == "ended") u["talk_ms"] = talkMs;
        m_ipc.Send(u.dump());
    }

    // Sent on change, and every 2 s as a heartbeat.
    void SendStatus(bool force) {
        if (!m_ipc.Connected()) return;
        json s{{"type", "status"},
               {"game", gsm::game::InGame() ? "ingame" : "menu"},
               {"mod_enabled", m_cfg.enabled},
               {"paused", gsm::game::IsPaused()},
               {"state", gsm::CallStateName(m_calls.State())},
               {"call_id", m_calls.CurrentId()},
               {"queue", m_calls.QueueSize()},
               {"block", gsm::BlockName(m_calls.LastBlock())}};
        std::string text = s.dump();
        uint32_t now = GetTickCount();
        if (force || text != m_lastStatus || now - m_lastStatusTick >= 2000) {
            m_ipc.Send(text);
            m_lastStatus = std::move(text);
            m_lastStatusTick = now;
        }
    }
} g_gsmSa;

} // namespace
