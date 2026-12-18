#include "AudioPlayer.h"
#include "Log.h"

#include "miniaudio.h"

#include <cmath>
#include <vector>
#include <windows.h>

namespace gsm {

struct AudioPlayer::Impl {
    ma_engine engine{};
    bool engineOk = false;

    // ring: ring.wav from the plugin folder, or a generated two-tone trill
    ma_sound ring{};
    bool ringLoaded = false;
    std::vector<float> ringPcm;
    ma_audio_buffer ringBuffer{};
    bool ringBufferOk = false;
    uint32_t ringCycleMs = 3000;
    bool ringPlaying = false;

    ma_sound voice{};
    bool voiceLoaded = false;
    bool voicePlaying = false;  // logically playing (may be paused with the game)

    float voiceVolume = 1.0f;
    float ringVolume = 0.7f;
    bool paused = false;

    void GenerateRingTone() {
        // 1.2 s trill alternating 1100/1400 Hz every 60 ms, then 1.8 s of silence.
        const uint32_t rate = 44100;
        const uint32_t onFrames = rate * 12 / 10;
        const uint32_t totalFrames = rate * 3;
        ringPcm.assign(totalFrames, 0.0f);
        for (uint32_t i = 0; i < onFrames; ++i) {
            double t = static_cast<double>(i) / rate;
            double freq = (static_cast<int>(t / 0.06) % 2) ? 1400.0 : 1100.0;
            double env = std::min(1.0, std::min(t, (onFrames - i) / static_cast<double>(rate)) / 0.01);
            ringPcm[i] = static_cast<float>(0.35 * env * std::sin(2.0 * 3.14159265358979 * freq * t));
        }
        ma_audio_buffer_config cfg = ma_audio_buffer_config_init(ma_format_f32, 1, totalFrames, ringPcm.data(), nullptr);
        cfg.sampleRate = rate;
        ringBufferOk = ma_audio_buffer_init(&cfg, &ringBuffer) == MA_SUCCESS;
        ringCycleMs = 3000;
    }
};

AudioPlayer::AudioPlayer() : m(std::make_unique<Impl>()) {}
AudioPlayer::~AudioPlayer() { Shutdown(); }

bool AudioPlayer::Init(const std::wstring& pluginDir, float voiceVolume, float ringVolume) {
    m->voiceVolume = voiceVolume;
    m->ringVolume = ringVolume;
    if (ma_engine_init(nullptr, &m->engine) != MA_SUCCESS) {
        GSM_LOG("audio: ma_engine_init failed");
        return false;
    }
    m->engineOk = true;

    std::wstring ringPath = pluginDir + L"\\ring.wav";
    const ma_uint32 flags = MA_SOUND_FLAG_NO_SPATIALIZATION | MA_SOUND_FLAG_DECODE;
    if (GetFileAttributesW(ringPath.c_str()) != INVALID_FILE_ATTRIBUTES &&
        ma_sound_init_from_file_w(&m->engine, ringPath.c_str(), flags, nullptr, nullptr, &m->ring) == MA_SUCCESS) {
        m->ringLoaded = true;
        float seconds = 0.0f;
        ma_sound_get_length_in_seconds(&m->ring, &seconds);
        m->ringCycleMs = seconds > 0.3f ? static_cast<uint32_t>(seconds * 1000.0f) : 3000;
        GSM_LOG("audio: using ring.wav (%u ms per ring)", m->ringCycleMs);
    } else {
        m->GenerateRingTone();
        if (m->ringBufferOk &&
            ma_sound_init_from_data_source(&m->engine, &m->ringBuffer, MA_SOUND_FLAG_NO_SPATIALIZATION, nullptr, &m->ring) == MA_SUCCESS) {
            m->ringLoaded = true;
        }
        GSM_LOG("audio: ring.wav not found, using built-in tone (loaded=%d)", m->ringLoaded);
    }
    if (m->ringLoaded) ma_sound_set_looping(&m->ring, MA_TRUE);
    return true;
}

void AudioPlayer::Shutdown() {
    if (!m || !m->engineOk) return;
    StopVoice();
    if (m->ringLoaded) ma_sound_uninit(&m->ring);
    if (m->ringBufferOk) ma_audio_buffer_uninit(&m->ringBuffer);
    ma_engine_uninit(&m->engine);
    m->ringLoaded = m->ringBufferOk = m->engineOk = false;
}

uint32_t AudioPlayer::RingCycleMs() const { return m->ringCycleMs; }

void AudioPlayer::StartRing() {
    if (!m->ringLoaded) return;
    ma_sound_seek_to_pcm_frame(&m->ring, 0);
    if (!m->paused) ma_sound_start(&m->ring);
    m->ringPlaying = true;
}

void AudioPlayer::StopRing() {
    if (!m->ringLoaded) return;
    ma_sound_stop(&m->ring);
    m->ringPlaying = false;
}

bool AudioPlayer::PlayVoice(const std::wstring& path) {
    StopVoice();
    if (!m->engineOk) return false;
    const ma_uint32 flags = MA_SOUND_FLAG_NO_SPATIALIZATION | MA_SOUND_FLAG_DECODE;
    if (ma_sound_init_from_file_w(&m->engine, path.c_str(), flags, nullptr, nullptr, &m->voice) != MA_SUCCESS) {
        GSM_LOG("audio: could not open voice file");
        return false;
    }
    m->voiceLoaded = true;
    if (!m->paused) ma_sound_start(&m->voice);
    m->voicePlaying = true;
    return true;
}

void AudioPlayer::StopVoice() {
    if (!m->voiceLoaded) return;
    ma_sound_stop(&m->voice);
    ma_sound_uninit(&m->voice);
    m->voiceLoaded = m->voicePlaying = false;
}

bool AudioPlayer::VoiceFinished() const {
    return !m->voiceLoaded || ma_sound_at_end(&m->voice);
}

uint32_t AudioPlayer::VoicePositionMs() const {
    if (!m->voiceLoaded) return 0;
    float seconds = 0.0f;
    ma_sound_get_cursor_in_seconds(&m->voice, &seconds);
    return static_cast<uint32_t>(seconds * 1000.0f);
}

uint32_t AudioPlayer::VoiceLengthMs() const {
    if (!m->voiceLoaded) return 0;
    float seconds = 0.0f;
    ma_sound_get_length_in_seconds(&m->voice, &seconds);
    return static_cast<uint32_t>(seconds * 1000.0f);
}

void AudioPlayer::Update(bool gamePaused, float gameVolume) {
    if (!m->engineOk) return;
    if (gamePaused != m->paused) {
        m->paused = gamePaused;
        if (gamePaused) {
            if (m->ringPlaying) ma_sound_stop(&m->ring);
            if (m->voicePlaying && m->voiceLoaded) ma_sound_stop(&m->voice);
        } else {
            if (m->ringPlaying) ma_sound_start(&m->ring);
            if (m->voicePlaying && m->voiceLoaded && !ma_sound_at_end(&m->voice)) ma_sound_start(&m->voice);
        }
    }
    if (gameVolume < 0.0f) gameVolume = 0.0f;
    if (gameVolume > 1.0f) gameVolume = 1.0f;
    if (m->ringLoaded) ma_sound_set_volume(&m->ring, m->ringVolume * gameVolume);
    if (m->voiceLoaded) ma_sound_set_volume(&m->voice, m->voiceVolume * gameVolume);
}

} // namespace gsm
