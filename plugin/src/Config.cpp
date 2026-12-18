#include "Config.h"

#include <cstdlib>
#include <windows.h>

namespace gsm {
namespace {

int ReadInt(const wchar_t* ini, const wchar_t* section, const wchar_t* key, int def) {
    return static_cast<int>(GetPrivateProfileIntW(section, key, def, ini));
}

bool ReadBool(const wchar_t* ini, const wchar_t* section, const wchar_t* key, bool def) {
    return ReadInt(ini, section, key, def ? 1 : 0) != 0;
}

float ReadFloat(const wchar_t* ini, const wchar_t* section, const wchar_t* key, float def) {
    wchar_t buf[64] = {};
    GetPrivateProfileStringW(section, key, L"", buf, 64, ini);
    if (!buf[0]) return def;
    return static_cast<float>(_wtof(buf));
}

std::wstring ReadString(const wchar_t* ini, const wchar_t* section, const wchar_t* key, const std::wstring& def) {
    wchar_t buf[1024] = {};
    GetPrivateProfileStringW(section, key, def.c_str(), buf, 1024, ini);
    return buf;
}

} // namespace

void Config::Load(const std::wstring& iniPath) {
    const wchar_t* ini = iniPath.c_str();
    enabled = ReadBool(ini, L"General", L"Enabled", enabled);
    toggleKey = ReadInt(ini, L"General", L"ToggleKey", toggleKey);

    maxRings = ReadInt(ini, L"Call", L"MaxRings", maxRings);
    ringCycleMs = ReadInt(ini, L"Call", L"RingCycleMs", ringCycleMs);
    autoAnswer = ReadBool(ini, L"Call", L"AutoAnswer", autoAnswer);
    answerGraceMs = ReadInt(ini, L"Call", L"AnswerGraceMs", answerGraceMs);
    hangupDelayMs = ReadInt(ini, L"Call", L"HangupDelayMs", hangupDelayMs);
    gapMs = ReadInt(ini, L"Call", L"GapMs", gapMs);
    allowInVehicle = ReadBool(ini, L"Call", L"AllowInVehicle", allowInVehicle);
    allowDuringMissions = ReadBool(ini, L"Call", L"AllowDuringMissions", allowDuringMissions);
    showCallerName = ReadBool(ini, L"Call", L"ShowCallerName", showCallerName);
    missionQuietMs = ReadInt(ini, L"Call", L"MissionQuietMs", missionQuietMs);

    answerKey = ReadInt(ini, L"Keys", L"AnswerKey", answerKey);
    hangupKey = ReadInt(ini, L"Keys", L"HangupKey", hangupKey);

    voiceVolume = ReadFloat(ini, L"Audio", L"VoiceVolume", voiceVolume);
    ringVolume = ReadFloat(ini, L"Audio", L"RingVolume", ringVolume);

    port = ReadInt(ini, L"Net", L"Port", port);

    companionAutoStart = ReadBool(ini, L"Companion", L"AutoStart", companionAutoStart);
    companionCommand = ReadString(ini, L"Companion", L"Command", companionCommand);
    companionArgs = ReadString(ini, L"Companion", L"Args", companionArgs);

    if (maxRings < 1) maxRings = 1;
    if (ringCycleMs < 500) ringCycleMs = 500;
}

} // namespace gsm
