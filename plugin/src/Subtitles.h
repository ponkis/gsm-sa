#pragma once
#include <cstdint>
#include <deque>
#include <memory>
#include <string>
#include <vector>

namespace gsm {

struct SubtitleChunk {
    std::string gxt;       // already converted to the GXT charset
    uint32_t startMs = 0;  // relative to the voice start
    uint32_t endMs = 0;
};

// Shows timed subtitle chunks through CMessages, only when the game's subtitle option
// is on. CMessages keeps a pointer to the text, so every string shown stays alive until
// the game no longer references it.
class Subtitles {
public:
    void Start(std::vector<SubtitleChunk> chunks, std::string labelGxt);
    void Update(uint32_t voicePosMs);
    void Stop();      // removes our message from the screen right away
    void Collect();   // frees strings the game no longer displays (call every frame)

    // Spreads chunks over the voice length proportionally to their length.
    static std::vector<SubtitleChunk> TimeEvenly(const std::vector<std::string>& gxtChunks, uint32_t totalMs);

private:
    std::vector<SubtitleChunk> m_chunks;
    std::string m_label;
    int m_shown = -1;
    std::deque<std::unique_ptr<std::string>> m_alive;
};

} // namespace gsm
