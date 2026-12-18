#pragma once

class CPed;

namespace gsm::phone {

// Uses the same script commands vanilla story calls use, so CJ behaves identically.
void RequestModel();
bool ModelLoaded();
void ReleaseModel();
void Start(CPed* ped);   // TASK_USE_MOBILE_PHONE(true) + SHUT_CHAR_UP(true)
void Stop(CPed* ped);    // TASK_USE_MOBILE_PHONE(false) + SHUT_CHAR_UP(false)

// Vanilla calls set $ONMISSION = 1 while ringing/talking so no story call or mission can
// start meanwhile. We do the same only when it was 0, and always undo our own change.
bool OnMission();
void ClaimMissionFlag();
void ReleaseMissionFlag();
void ForgetMissionFlag();  // after a save load: the game reset script memory itself
bool WeHoldMissionFlag();

} // namespace gsm::phone
