#pragma once
#include <cstdint>
#include <memory>
#include <string>

namespace gsm {

// Plays the ring and the caller's voice with miniaudio, outside the game's audio engine
// (so it can't clash with mission audio slots). Volume follows the game's SFX slider and
// fades; playback pauses while the game is paused.
class AudioPlayer {
public:
    AudioPlayer();
    ~AudioPlayer();

    bool Init(const std::wstring& pluginDir, float voiceVolume, float ringVolume);
    void Shutdown();

    // Length of one ring cycle in ms (ring.wav length, or the built-in tone).
    uint32_t RingCycleMs() const;
    void StartRing();
    void StopRing();

    bool PlayVoice(const std::wstring& path);
    void StopVoice();
    bool VoiceFinished() const;
    uint32_t VoicePositionMs() const;
    uint32_t VoiceLengthMs() const;

    // Call every frame. gameVolume = SFX master * fader (0..1).
    void Update(bool gamePaused, float gameVolume);

private:
    struct Impl;
    std::unique_ptr<Impl> m;
};

} // namespace gsm
