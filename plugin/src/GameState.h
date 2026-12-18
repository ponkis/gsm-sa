#pragma once
#include <cstdint>

class CPed;

namespace gsm {

struct Config;

// Why a call can't ring right now (also reported in logs/status).
enum class Block {
    None,
    NoPlayer,
    NotPlaying,       // wasted / busted / mission failed screen
    Dead,
    Cutscene,
    Widescreen,
    Fading,
    ControlsDisabled,
    Water,
    InAir,
    Vehicle,
    Minigame,
    Jetpack,
    VanillaCall,      // a story call is ringing or CJ already has the phone out
    MissionBusy,      // missions not allowed, or mission dialogue is playing
};

const char* BlockName(Block b);

namespace game {

CPed* Player();
bool InGame();                  // a player ped exists (not at the main menu)
bool IsPaused();
float SfxVolume();              // SFX slider * fader, 0..1
bool SubtitlesEnabled();
bool IsPhoneTaskActive(CPed* ped);
bool AnyMissionAudioIs(int audioEvent);
bool AnyMissionAudioLoaded();
bool SubtitleOnScreen();

// Conditions that stop a call from ringing (checked while waiting and while ringing).
// phoneIsOurs: CJ's phone task belongs to our call, so it isn't a vanilla call.
Block HardBlock(const Config& cfg, bool phoneIsOurs);

// True when the player is dead/busted/gone or a cutscene started: the call must end.
bool IsFatal();

} // namespace game
} // namespace gsm
