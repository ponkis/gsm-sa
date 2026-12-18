#include "Subtitles.h"
#include "GameState.h"

#include "plugin.h"
#include "CMessages.h"

namespace gsm {
namespace {
bool IsOurs(const char* p, const std::deque<std::unique_ptr<std::string>>& alive) {
    if (!p) return false;
    for (const auto& s : alive)
        if (s->c_str() == p) return true;
    return false;
}
} // namespace

void Subtitles::Start(std::vector<SubtitleChunk> chunks, std::string labelGxt) {
    m_chunks = std::move(chunks);
    m_label = std::move(labelGxt);
    m_shown = -1;
}

void Subtitles::Update(uint32_t voicePosMs) {
    if (m_chunks.empty() || !game::SubtitlesEnabled()) return;
    int current = -1;
    for (size_t i = 0; i < m_chunks.size(); ++i)
        if (voicePosMs >= m_chunks[i].startMs) current = static_cast<int>(i);
    if (current < 0 || current == m_shown) return;
    m_shown = current;

    const SubtitleChunk& c = m_chunks[current];
    std::string text = m_label.empty() ? c.gxt : "~y~" + m_label + ":~w~ " + c.gxt;
    m_alive.push_back(std::make_unique<std::string>(std::move(text)));
    uint32_t remaining = c.endMs > voicePosMs ? c.endMs - voicePosMs : 0;
    uint32_t duration = remaining + 400 < 1500 ? 1500 : remaining + 400;
    CMessages::AddMessageJumpQ(m_alive.back()->c_str(), duration, 0, false);
}

void Subtitles::Stop() {
    for (auto& msg : CMessages::BriefMessages)
        if (IsOurs(msg.m_pText, m_alive)) msg.m_dwTime = 0;  // expires on the next CMessages::Process
    m_chunks.clear();
    m_shown = -1;
}

void Subtitles::Collect() {
    if (m_alive.empty()) return;
    std::deque<std::unique_ptr<std::string>> keep;
    for (auto& s : m_alive) {
        bool referenced = false;
        for (const auto& msg : CMessages::BriefMessages)
            if (msg.m_pText == s->c_str()) referenced = true;
        // keep the strings of the call in progress even between chunks
        if (referenced || (!m_chunks.empty() && &s == &m_alive.back())) keep.push_back(std::move(s));
    }
    m_alive = std::move(keep);
}

std::vector<SubtitleChunk> Subtitles::TimeEvenly(const std::vector<std::string>& gxtChunks, uint32_t totalMs) {
    std::vector<SubtitleChunk> out;
    size_t totalChars = 0;
    for (const auto& c : gxtChunks) totalChars += c.size() + 2;
    if (totalChars == 0) return out;
    uint32_t t = 0;
    for (const auto& c : gxtChunks) {
        uint32_t len = static_cast<uint32_t>(static_cast<uint64_t>(totalMs) * (c.size() + 2) / totalChars);
        out.push_back({c, t, t + len});
        t += len;
    }
    return out;
}

} // namespace gsm
