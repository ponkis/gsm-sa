#pragma once
#include "AudioPlayer.h"
#include "GameState.h"
#include "Subtitles.h"

#include <cstdint>
#include <deque>
#include <functional>
#include <optional>
#include <string>
#include <vector>

namespace gsm {

struct Config;

struct CallRequest {
    std::string id;
    std::wstring wavPath;
    std::string callerGxt;               // caller name for the subtitle label / help text
    std::vector<SubtitleChunk> subs;     // timed chunks; empty = split `fallbackText` evenly
    std::string fallbackText;            // UTF-8
    uint64_t deadlineTick = 0;           // GetTickCount64() after which a waiting call expires (0 = never)
    bool deleteWavAfter = false;
};

enum class CallState { Idle, Waiting, Ringing, Answering, Talking, HangingUp, Gap };
const char* CallStateName(CallState s);

// Reported to the companion/bot: state is one of waiting|ringing|answered|ended.
// reason (only for ended): completed|hung_up|missed|expired|interrupted|failed|cancelled.
using CallUpdateFn = std::function<void(const std::string& id, const char* state, const char* reason, uint32_t talkMs)>;

class CallManager {
public:
    CallManager(const Config& cfg, AudioPlayer& audio, CallUpdateFn onUpdate);

    void Enqueue(CallRequest req);
    void Cancel(const std::string& id);
    void CancelPending();    // drops queued calls and one that hasn't been answered yet
    void Tick();
    void ResetAfterLoad();   // save loaded / new game: drop the call without touching the old ped
    void Shutdown();

    CallState State() const { return m_state; }
    bool Busy() const { return m_state != CallState::Idle || !m_queue.empty(); }
    size_t QueueSize() const { return m_queue.size(); }
    Block LastBlock() const { return m_lastBlock; }
    const std::string& CurrentId() const;

private:
    void StartRinging();
    void StopRinging();
    void Answer();
    void BeginTalking();
    void HangUp(const char* reason);
    void Abort(const char* reason);          // ends immediately (phone put away if possible)
    void Finish(const char* reason, uint32_t talkMs);
    void Notify(const char* state, const char* reason = "", uint32_t talkMs = 0);
    bool AnswerPressed();
    bool HangupPressed();
    bool MissionQuiet();

    const Config& m_cfg;
    AudioPlayer& m_audio;
    CallUpdateFn m_onUpdate;
    Subtitles m_subs;

    std::deque<CallRequest> m_queue;
    std::optional<CallRequest> m_call;
    CallState m_state = CallState::Idle;
    uint32_t m_stateStart = 0;     // game time (stops while paused)
    bool m_phoneOut = false;
    bool m_voiceStarted = false;
    const char* m_endReason = "";
    uint32_t m_talkMs = 0;
    uint32_t m_lastNoise = 0;      // last time mission dialogue was seen
    Block m_lastBlock = Block::None;
    bool m_prevAnswer = false;
    bool m_prevHangup = false;
    char m_helpText[256] = {};
};

} // namespace gsm
