#include "PhoneControl.h"
#include "Log.h"

#include "plugin.h"
#include "CPed.h"
#include "CTheScripts.h"
#include "extensions/ScriptCommands.h"

using namespace plugin;

namespace gsm::phone {
namespace {
constexpr int kCellphoneModel = 330;
bool g_weHoldFlag = false;

int* MissionFlagPtr() {
    if (CTheScripts::OnAMissionFlag <= 0) return nullptr;  // scripts not initialised yet
    return reinterpret_cast<int*>(&CTheScripts::ScriptSpace[CTheScripts::OnAMissionFlag]);
}
} // namespace

void RequestModel() { Command<Commands::REQUEST_MODEL>(kCellphoneModel); }
bool ModelLoaded() { return Command<Commands::HAS_MODEL_LOADED>(kCellphoneModel); }
void ReleaseModel() { Command<Commands::MARK_MODEL_AS_NO_LONGER_NEEDED>(kCellphoneModel); }

void Start(CPed* ped) {
    if (!ped) return;
    Command<Commands::TASK_USE_MOBILE_PHONE>(ped, true);
    Command<Commands::SHUT_CHAR_UP>(ped, true);
}

void Stop(CPed* ped) {
    if (!ped) return;
    Command<Commands::TASK_USE_MOBILE_PHONE>(ped, false);
    Command<Commands::SHUT_CHAR_UP>(ped, false);
}

bool OnMission() {
    int* flag = MissionFlagPtr();
    return flag && *flag != 0;
}

void ClaimMissionFlag() {
    int* flag = MissionFlagPtr();
    if (!flag || g_weHoldFlag || *flag != 0) return;
    *flag = 1;
    g_weHoldFlag = true;
    GSM_LOG("phone: claimed $ONMISSION");
}

void ReleaseMissionFlag() {
    if (!g_weHoldFlag) return;
    g_weHoldFlag = false;
    if (int* flag = MissionFlagPtr(); flag && *flag == 1) *flag = 0;
    GSM_LOG("phone: released $ONMISSION");
}

void ForgetMissionFlag() { g_weHoldFlag = false; }

bool WeHoldMissionFlag() { return g_weHoldFlag; }

} // namespace gsm::phone
