#include "IpcClient.h"
#include "Log.h"

#include <winsock2.h>
#include <ws2tcpip.h>

#include <chrono>

namespace gsm {

void IpcClient::Start(int port) {
    if (m_thread.joinable()) return;
    m_port = port;
    m_stop = false;
    m_thread = std::thread([this] { Run(); });
}

void IpcClient::Stop() {
    m_stop = true;
    if (m_thread.joinable()) m_thread.join();
}

void IpcClient::Send(std::string line) {
    std::lock_guard lock(m_mutex);
    if (!m_connected) return;  // nobody listening; status is re-sent on connect
    if (m_outbox.size() > 256) m_outbox.pop_front();
    line.push_back('\n');
    m_outbox.push_back(std::move(line));
}

bool IpcClient::Poll(std::string& outLine) {
    std::lock_guard lock(m_mutex);
    if (m_inbox.empty()) return false;
    outLine = std::move(m_inbox.front());
    m_inbox.pop_front();
    return true;
}

void IpcClient::Run() {
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
        GSM_LOG("ipc: WSAStartup failed");
        return;
    }
    bool loggedWaiting = false;

    while (!m_stop) {
        SOCKET s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        sockaddr_in addr{};
        addr.sin_family = AF_INET;
        addr.sin_port = htons(static_cast<u_short>(m_port));
        inet_pton(AF_INET, "127.0.0.1", &addr.sin_addr);

        if (s == INVALID_SOCKET || connect(s, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) != 0) {
            if (s != INVALID_SOCKET) closesocket(s);
            if (!loggedWaiting) {
                GSM_LOG("ipc: companion not reachable on port %d, retrying every 2 s", m_port);
                loggedWaiting = true;
            }
            for (int i = 0; i < 20 && !m_stop; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(100));
            continue;
        }

        u_long nonBlocking = 1;
        ioctlsocket(s, FIONBIO, &nonBlocking);
        BOOL noDelay = TRUE;
        setsockopt(s, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<const char*>(&noDelay), sizeof(noDelay));
        {
            std::lock_guard lock(m_mutex);
            m_outbox.clear();
            m_connected = true;
        }
        m_justConnected = true;
        loggedWaiting = false;
        GSM_LOG("ipc: connected to companion");

        std::string readBuf;
        std::string pending;  // partially sent data
        bool alive = true;
        while (alive && !m_stop) {
            // send
            if (pending.empty()) {
                std::lock_guard lock(m_mutex);
                while (!m_outbox.empty()) {
                    pending += m_outbox.front();
                    m_outbox.pop_front();
                }
            }
            while (!pending.empty()) {
                int n = send(s, pending.data(), static_cast<int>(pending.size()), 0);
                if (n > 0) {
                    pending.erase(0, n);
                } else {
                    if (WSAGetLastError() != WSAEWOULDBLOCK) alive = false;
                    break;
                }
            }

            // receive (wait up to 50 ms for data)
            fd_set readSet;
            FD_ZERO(&readSet);
            FD_SET(s, &readSet);
            timeval tv{0, 50 * 1000};
            if (select(0, &readSet, nullptr, nullptr, &tv) > 0) {
                char buf[4096];
                int n = recv(s, buf, sizeof(buf), 0);
                if (n > 0) {
                    readBuf.append(buf, n);
                    size_t nl;
                    while ((nl = readBuf.find('\n')) != std::string::npos) {
                        std::string line = readBuf.substr(0, nl);
                        readBuf.erase(0, nl + 1);
                        if (!line.empty() && line.back() == '\r') line.pop_back();
                        if (!line.empty()) {
                            std::lock_guard lock(m_mutex);
                            m_inbox.push_back(std::move(line));
                        }
                    }
                    if (readBuf.size() > 1 << 20) alive = false;  // garbage, drop the connection
                } else if (n == 0 || WSAGetLastError() != WSAEWOULDBLOCK) {
                    alive = false;
                }
            }
        }

        closesocket(s);
        {
            std::lock_guard lock(m_mutex);
            m_connected = false;
            m_outbox.clear();
        }
        if (!m_stop) GSM_LOG("ipc: disconnected from companion");
    }
    WSACleanup();
}

} // namespace gsm
