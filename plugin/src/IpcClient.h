#pragma once
#include <atomic>
#include <deque>
#include <mutex>
#include <string>
#include <thread>

namespace gsm {

// Connects to the companion app on 127.0.0.1:<port> and exchanges newline-delimited JSON.
// Runs on its own thread and reconnects forever. It never touches game memory: the game
// thread drains Poll() and pushes with Send().
class IpcClient {
public:
    ~IpcClient() {
        // at DLL unload we can't join under the loader lock; the process is ending anyway
        m_stop = true;
        if (m_thread.joinable()) m_thread.detach();
    }

    void Start(int port);
    void Stop();   // joins; call from a game shutdown event

    bool Connected() const { return m_connected; }
    // Returns true once per new connection (to send hello/status).
    bool TakeJustConnected() { return m_justConnected.exchange(false); }

    void Send(std::string line);         // one JSON object, no newline
    bool Poll(std::string& outLine);     // next received line, if any

private:
    void Run();

    int m_port = 0;
    std::thread m_thread;
    std::atomic<bool> m_stop{false};
    std::atomic<bool> m_connected{false};
    std::atomic<bool> m_justConnected{false};
    std::mutex m_mutex;
    std::deque<std::string> m_inbox;
    std::deque<std::string> m_outbox;
};

} // namespace gsm
