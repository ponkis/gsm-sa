#include "CallManager.h"
#include "Config.h"
#include "GxtText.h"
#include "Log.h"
#include "PhoneControl.h"

#include "plugin.h"
#include "CHud.h"
#include "CPad.h"
#include "CPed.h"
#include "CTimer.h"

#include <cstdio>
#include <windows.h>

namespace gsm {

namespace {
uint32_t Now() { return CTimer::m_snTimeInMilliseconds; }
}

const char* CallStateName(CallState s) {
    switch (s) {
    case CallState::Idle: return "idle";
    case CallState::Waiting: return "waiting";
    case CallState::Ringing: return "ringing";
    case CallState::Answering: return "answering";
    case CallState::Talking: return "talking";
    case CallState::HangingUp: return "hanging_up";
    case CallState::Gap: return "gap";
    }
    return "?";
}

CallManager::CallManager(const Config& cfg, AudioPlayer& audio, CallUpdateFn onUpdate)
    : m_cfg(cfg), m_audio(audio), m_onUpdate(std::move(onUpdate)) {}

const std::string& CallManager::CurrentId() const {
    static const std::string empty;
    return m_call ? m_call->id : empty;
}

void CallManager::Enqueue(CallRequest req) {
    GSM_LOG("call %s: queued (queue=%zu)", req.id.c_str(), m_queue.size() + 1);
    m_queue.push_back(std::move(req));
}

void CallManager::Cancel(const std::string& id) {
    for (auto it = m_queue.begin(); it != m_queue.end(); ++it) {
        if (it->id == id) {
            if (m_onUpdate) m_onUpdate(id, "ended", "cancelled", 0);
            m_queue.erase(it);
            return;
        }
    }
    if (m_call && m_call->id == id) {
        if (m_state == CallState::Waiting || m_state == CallState::Ringing) {
            StopRinging();
            Finish("cancelled", 0);
        } else if (m_state == CallState::Answering || m_state == CallState::Talking) {
            HangUp("cancelled");
        }
    }
}

void CallManager::CancelPending() {
    while (!m_queue.empty()) {
        if (m_onUpdate) m_onUpdate(m_queue.front().id, "ended", "cancelled", 0);
        if (m_queue.front().deleteWavAfter) DeleteFileW(m_queue.front().wavPath.c_str());
        m_queue.pop_front();
    }
    if (m_call && (m_state == CallState::Waiting || m_state == CallState::Ringing)) {
        StopRinging();
        Finish("cancelled", 0);
    }
}

void CallManager::Notify(const char* state, const char* reason, uint32_t talkMs) {
    if (!m_call) return;
    GSM_LOG("call %s: %s %s %u", m_call->id.c_str(), state, reason, talkMs);
    if (m_onUpdate) m_onUpdate(m_call->id, state, reason, talkMs);
}

bool CallManager::AnswerPressed() {
    bool down;
    if (m_cfg.answerKey) {
        down = (GetAsyncKeyState(m_cfg.answerKey) & 0x8000) != 0;
    } else {
        down = CPad::GetPad(0)->NewState.LeftShoulder1 != 0;  // PED_ANSWER_PHONE (Tab)
    }
    bool pressed = down && !m_prevAnswer;
    m_prevAnswer = down;
    return pressed;
}

bool CallManager::HangupPressed() {
    bool down;
    if (m_cfg.hangupKey) {
        down = (GetAsyncKeyState(m_cfg.hangupKey) & 0x8000) != 0;
    } else {
        CPed* ped = game::Player();
        CPad* pad = CPad::GetPad(0);
        // on foot: enter/exit (the vanilla "skip call" button); in a car that would bail out,
        // so use the answer button again
        down = (ped && ped->bInVehicle) ? pad->NewState.LeftShoulder1 != 0 : pad->NewState.ButtonTriangle != 0;
    }
    bool pressed = down && !m_prevHangup;
    m_prevHangup = down;
    return pressed;
}

// During missions, ring only after mission dialogue has been quiet for a while.
bool CallManager::MissionQuiet() {
    if (!phone::OnMission() || phone::WeHoldMissionFlag()) return true;
    if (game::SubtitleOnScreen() || game::AnyMissionAudioLoaded()) m_lastNoise = Now();
    return Now() - m_lastNoise >= static_cast<uint32_t>(m_cfg.missionQuietMs);
}

void CallManager::StartRinging() {
    phone::ClaimMissionFlag();
    m_audio.StartRing();
    m_state = CallState::Ringing;
    m_stateStart = Now();
    m_prevAnswer = true;  // ignore a key that was already held down
    if (m_cfg.autoAnswer) {
        std::snprintf(m_helpText, sizeof(m_helpText), "Incoming call: ~y~%s~w~", m_call->callerGxt.c_str());
    } else {
        std::snprintf(m_helpText, sizeof(m_helpText), "~y~%s~w~ is calling. Press ~k~~PED_ANSWER_PHONE~ to answer.",
                      m_call->callerGxt.c_str());
    }
    CHud::SetHelpMessage(m_helpText, true, false, false);
    Notify("ringing");
}

void CallManager::StopRinging() {
    m_audio.StopRing();
    phone::ReleaseMissionFlag();
}

void CallManager::Answer() {
    m_audio.StopRing();
    phone::RequestModel();
    m_state = CallState::Answering;
    m_stateStart = Now();
    m_phoneOut = false;
    m_voiceStarted = false;
    Notify("answered");
}

void CallManager::BeginTalking() {
    if (!m_audio.PlayVoice(m_call->wavPath)) {
        HangUp("failed");
        return;
    }
    std::vector<SubtitleChunk> chunks = m_call->subs;
    if (chunks.empty() && !m_call->fallbackText.empty()) {
        chunks = Subtitles::TimeEvenly(SplitSubtitles(Utf8ToGxt(m_call->fallbackText)), m_audio.VoiceLengthMs());
    }
    m_subs.Start(std::move(chunks), m_cfg.showCallerName ? m_call->callerGxt : std::string());
    m_voiceStarted = true;
    m_state = CallState::Talking;
    m_stateStart = Now();
    m_prevHangup = true;
}

void CallManager::HangUp(const char* reason) {
    m_talkMs = m_voiceStarted ? m_audio.VoicePositionMs() : 0;
    if (std::string_view(reason) == "completed") m_talkMs = m_audio.VoiceLengthMs();
    m_audio.StopVoice();
    m_subs.Stop();
    if (m_phoneOut) phone::Stop(game::Player());
    m_endReason = reason;
    m_state = CallState::HangingUp;
    m_stateStart = Now();
}

void CallManager::Abort(const char* reason) {
    uint32_t talkMs = m_voiceStarted ? m_audio.VoicePositionMs() : 0;
    m_audio.StopRing();
    m_audio.StopVoice();
    m_subs.Stop();
    CPed* ped = game::Player();
    if (m_phoneOut && ped && ped->IsAlive()) phone::Stop(ped);
    if (m_phoneOut) phone::ReleaseModel();
    phone::ReleaseMissionFlag();
    Finish(reason, talkMs);
}

void CallManager::Finish(const char* reason, uint32_t talkMs) {
    Notify("ended", reason, talkMs);
    if (m_call && m_call->deleteWavAfter) DeleteFileW(m_call->wavPath.c_str());
    m_call.reset();
    m_phoneOut = m_voiceStarted = false;
    m_state = CallState::Gap;
    m_stateStart = Now();
}

void CallManager::Tick() {
    bool paused = game::IsPaused();
    m_audio.Update(paused, game::SfxVolume());
    m_subs.Collect();
    if (paused) return;

    const uint64_t wallNow = GetTickCount64();
    const uint32_t now = Now();

    switch (m_state) {
    case CallState::Idle:
        if (!m_queue.empty() && game::InGame()) {
            m_call = std::move(m_queue.front());
            m_queue.pop_front();
            m_state = CallState::Waiting;
            m_stateStart = now;
            m_lastBlock = Block::None;
            m_lastNoise = now;
            Notify("waiting");
        }
        break;

    case CallState::Waiting: {
        if (m_call->deadlineTick && wallNow > m_call->deadlineTick) {
            Finish("expired", 0);
            break;
        }
        Block b = game::HardBlock(m_cfg, false);
        if (b == Block::None && phone::OnMission() && !phone::WeHoldMissionFlag()) {
            if (!m_cfg.allowDuringMissions || !MissionQuiet()) b = Block::MissionBusy;
        }
        if (b != m_lastBlock) {
            GSM_LOG("call %s: waiting, block=%s", m_call->id.c_str(), BlockName(b));
            m_lastBlock = b;
        }
        if (b == Block::None) StartRinging();
        break;
    }

    case CallState::Ringing: {
        Block b = game::HardBlock(m_cfg, false);
        if (b != Block::None) {
            // like vanilla: an unsafe moment cancels the ringing, the call rings again later
            GSM_LOG("call %s: ringing interrupted by %s, back to waiting", m_call->id.c_str(), BlockName(b));
            StopRinging();
            m_lastBlock = b;
            m_state = CallState::Waiting;
            m_stateStart = now;
            Notify("waiting");
            break;
        }
        uint32_t elapsed = now - m_stateStart;
        uint32_t cycle = m_audio.RingCycleMs();
        if (AnswerPressed() || (m_cfg.autoAnswer && elapsed >= 2 * cycle)) {
            Answer();
        } else if (elapsed >= cycle * static_cast<uint32_t>(m_cfg.maxRings)) {
            StopRinging();
            Finish("missed", 0);
        }
        break;
    }

    case CallState::Answering:
        if (game::IsFatal()) {
            Abort("interrupted");
            break;
        }
        if (!m_phoneOut && (phone::ModelLoaded() || now - m_stateStart > 3000)) {
            phone::Start(game::Player());
            m_phoneOut = true;
            m_stateStart = now;
        } else if (m_phoneOut && now - m_stateStart >= static_cast<uint32_t>(m_cfg.answerGraceMs)) {
            BeginTalking();
        }
        break;

    case CallState::Talking:
        if (game::IsFatal()) {
            Abort("interrupted");
            break;
        }
        if (now - m_stateStart > 1000 && !game::IsPhoneTaskActive(game::Player())) {
            GSM_LOG("call %s: phone task ended by the game", m_call->id.c_str());
            Abort("interrupted");
            break;
        }
        if (HangupPressed()) {
            HangUp("hung_up");
            break;
        }
        m_subs.Update(m_audio.VoicePositionMs());
        if (m_audio.VoiceFinished()) HangUp("completed");
        break;

    case CallState::HangingUp:
        if (game::IsFatal() || now - m_stateStart >= static_cast<uint32_t>(m_cfg.hangupDelayMs)) {
            phone::ReleaseModel();
            phone::ReleaseMissionFlag();
            Finish(m_endReason, m_talkMs);
        }
        break;

    case CallState::Gap:
        if (now - m_stateStart >= static_cast<uint32_t>(m_cfg.gapMs)) m_state = CallState::Idle;
        break;
    }
}

void CallManager::ResetAfterLoad() {
    // the game rebuilt the world and script memory; the old ped and flag are gone
    phone::ForgetMissionFlag();
    m_audio.StopRing();
    m_audio.StopVoice();
    m_subs.Stop();
    if (m_call) {
        m_phoneOut = false;  // don't send commands to a ped that no longer exists
        Notify("ended", "interrupted", 0);
        if (m_call->deleteWavAfter) DeleteFileW(m_call->wavPath.c_str());
        m_call.reset();
    }
    m_state = CallState::Idle;
}

void CallManager::Shutdown() {
    m_audio.StopRing();
    m_audio.StopVoice();
    phone::ReleaseMissionFlag();
}

} // namespace gsm
