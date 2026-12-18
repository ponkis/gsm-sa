#include "GameState.h"
#include "Config.h"

#include "plugin.h"
#include "common.h"
#include "CAudioEngine.h"
#include "CAEAudioHardware.h"
#include "CCamera.h"
#include "CCutsceneMgr.h"
#include "CMenuManager.h"
#include "CMessages.h"
#include "CPad.h"
#include "CPed.h"
#include "CPedIntelligence.h"
#include "CPlayerInfo.h"
#include "CTheScripts.h"
#include "CTimer.h"
#include "CWorld.h"
#include "eTaskType.h"
#include "extensions/ScriptCommands.h"

using namespace plugin;

namespace gsm {

const char* BlockName(Block b) {
    switch (b) {
    case Block::None: return "none";
    case Block::NoPlayer: return "no_player";
    case Block::NotPlaying: return "not_playing";
    case Block::Dead: return "dead";
    case Block::Cutscene: return "cutscene";
    case Block::Widescreen: return "widescreen";
    case Block::Fading: return "fading";
    case Block::ControlsDisabled: return "controls_disabled";
    case Block::Water: return "water";
    case Block::InAir: return "in_air";
    case Block::Vehicle: return "vehicle";
    case Block::Minigame: return "minigame";
    case Block::Jetpack: return "jetpack";
    case Block::VanillaCall: return "vanilla_call";
    case Block::MissionBusy: return "mission_busy";
    }
    return "?";
}

namespace game {

constexpr int kMobRingEvent = 23000;  // AE_SCRIPT_SLOT_MOBRING, the story-call ring

CPed* Player() { return FindPlayerPed(); }

bool InGame() { return Player() != nullptr; }

bool IsPaused() {
    return CTimer::m_UserPause || CTimer::m_CodePause || FrontEndMenuManager.m_bMenuActive;
}

float SfxVolume() {
    return AEAudioHardware.m_fEffectMasterScalingFactor * AEAudioHardware.m_fEffectsFaderScalingFactor;
}

bool SubtitlesEnabled() { return FrontEndMenuManager.m_bPrefsShowSubtitles; }

bool IsPhoneTaskActive(CPed* ped) {
    return ped && ped->m_pIntelligence &&
           ped->m_pIntelligence->m_TaskMgr.FindActiveTaskByType(TASK_COMPLEX_USE_MOBILE_PHONE) != nullptr;
}

bool AnyMissionAudioIs(int audioEvent) {
    for (const auto& link : AudioEngine.m_scriptAudio.wavLinks)
        if (link.m_nAudioEvent == audioEvent) return true;
    return false;
}

bool AnyMissionAudioLoaded() {
    for (const auto& link : AudioEngine.m_scriptAudio.wavLinks)
        if (link.m_nAudioEvent > 0) return true;
    return false;
}

bool SubtitleOnScreen() { return CMessages::BriefMessages[0].m_pText != nullptr; }

bool IsFatal() {
    CPed* ped = Player();
    if (!ped) return true;
    if (CWorld::Players[CWorld::PlayerInFocus].m_nPlayerState != PLAYERSTATE_PLAYING) return true;
    if (!ped->IsAlive()) return true;
    if (CCutsceneMgr::ms_running) return true;
    return false;
}

Block HardBlock(const Config& cfg, bool phoneIsOurs) {
    CPed* ped = Player();
    if (!ped) return Block::NoPlayer;
    if (CWorld::Players[CWorld::PlayerInFocus].m_nPlayerState != PLAYERSTATE_PLAYING) return Block::NotPlaying;
    if (!ped->IsAlive()) return Block::Dead;
    if (CCutsceneMgr::ms_running) return Block::Cutscene;
    if (TheCamera.m_bWideScreenOn) return Block::Widescreen;
    if (TheCamera.GetFading() || TheCamera.GetScreenFadeStatus() != 0) return Block::Fading;
    if (CPad::GetPad(0)->DisablePlayerControls) return Block::ControlsDisabled;
    if (CTheScripts::bMiniGameInProgress) return Block::Minigame;
    if (Command<Commands::IS_CHAR_IN_WATER>(ped)) return Block::Water;
    if (ped->bInVehicle && !cfg.allowInVehicle) return Block::Vehicle;
    if (!ped->bInVehicle && ped->bIsInTheAir) return Block::InAir;
    if (ped->m_pIntelligence && ped->m_pIntelligence->m_TaskMgr.FindActiveTaskByType(TASK_SIMPLE_JETPACK))
        return Block::Jetpack;
    if (!phoneIsOurs && IsPhoneTaskActive(ped)) return Block::VanillaCall;
    if (!phoneIsOurs && AnyMissionAudioIs(kMobRingEvent)) return Block::VanillaCall;
    return Block::None;
}

} // namespace game
} // namespace gsm
