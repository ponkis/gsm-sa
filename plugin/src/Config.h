#pragma once
#include <string>

namespace gsm {

// Values from gsm-sa.ini (next to the .asi). Missing keys use these defaults.
struct Config {
    // [General]
    bool enabled = true;          // Discord calls on/off at startup (toggle in game with ToggleKey)
    int toggleKey = 0x78;         // VK code, default F9 (used together with Shift)

    // [Call]
    int maxRings = 7;             // vanilla rings up to 7 times
    int ringCycleMs = 3000;       // one ring + pause (overridden by ring.wav length)
    bool autoAnswer = false;
    int answerGraceMs = 1500;     // phone travels to CJ's ear before the voice starts
    int hangupDelayMs = 1500;     // phone goes back to the pocket
    int gapMs = 5000;             // pause between two calls
    bool allowInVehicle = true;
    bool allowDuringMissions = true;
    bool showCallerName = true;
    int missionQuietMs = 3000;    // during missions: no subtitles for this long before ringing

    // [Keys] 0 = use the game's own buttons (answer = PED_ANSWER_PHONE, hang up = enter/exit)
    int answerKey = 0;
    int hangupKey = 0;

    // [Audio]
    float voiceVolume = 1.0f;
    float ringVolume = 0.7f;

    // [Net]
    int port = 42169;

    // [Companion] started by the plugin when it isn't running yet (empty command = never)
    bool companionAutoStart = true;
    std::wstring companionCommand;
    std::wstring companionArgs = L"--exit-with-game";

    void Load(const std::wstring& iniPath);
};

} // namespace gsm
