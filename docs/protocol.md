# gsm-sa protocol (v1)

```
hennessy bot (gsm_link.py)  ── WebSocket ws://<server>:<GSM_PORT>/gsm ──  companion  ── TCP 127.0.0.1:42169 ──  gsm-sa.asi
```
All messages are JSON objects with a `type`. Text is UTF-8.

## Bot ⇄ companion (WebSocket)

The companion connects and sends `hello` first; anything else, or a wrong token, closes the socket (code 4001).
A new connection replaces an older one.

| Direction | Message |
|---|---|
| companion → bot | `{"type":"hello","v":1,"role":"companion","token":"…"}` |
| bot → companion | `{"type":"hello.ok","v":1}` |
| companion → bot | `{"type":"status","game":"offline\|menu\|ingame","mod_enabled":bool,"state":"idle\|preparing\|waiting\|ringing\|answering\|talking\|hanging_up\|gap","busy":bool,"can_accept":bool,"loading":bool,"paused":bool,"block":"none\|water\|…","call_id":str\|null,"voices":[{"id","name","cloned"}],"engine":"xtts\|sapi\|…"}` on change and every 5 s |
| bot → companion | `{"type":"call.offer","id","text","voice","lang":"auto\|en\|es","from","deadline_ms"}` when `can_accept` is true |
| bot → companion | `{"type":"call.cancel","id"}` |
| companion → bot | `{"type":"call.update","id","state":"preparing\|waiting\|ringing\|answered\|ended","reason"?,"talk_ms"?,"detail"?,"voice"?}` |

The bot treats the companion as offline after 15 s without a message. A busy companion may set `can_accept` while one call is in the game so it can prepare the next call.

## Companion ⇄ plugin (TCP, one JSON object per line)

The plugin connects (and reconnects every 2 s); only one plugin connection is accepted.

| Direction | Message |
|---|---|
| plugin → companion | `{"type":"hello","v":1,"plugin":"gsm-sa","version":"0.2.0"}` |
| plugin → companion | `{"type":"status","game":"menu\|ingame","mod_enabled":bool,"paused":bool,"state":<call state>,"call_id":str,"queue":int,"block":str}` on change and every 2 s |
| companion → plugin | `{"type":"play","id","wav_path","caller_label","text","subs":[{"text","start_ms","end_ms"}],"deadline_ms","delete_after":bool}` |
| companion → plugin | `{"type":"cancel","id"}` / `{"type":"ping"}` |
| plugin → companion | `{"type":"update","id","state":"waiting\|ringing\|answered\|ended","reason"?,"talk_ms"?,"detail"?}` |

`subs` may be empty; the plugin then spreads `text` over the audio length. The plugin converts text to the game's
GXT charset and strips formatting tokens itself.

## Call outcomes (`reason` of `ended`)

| reason | meaning | caller's cooldown |
|---|---|---|
| `completed` | CJ heard the whole message | kept |
| `hung_up` | CJ hung up (`talk_ms` = how long he listened) | kept |
| `missed` | not answered after `MaxRings` rings | kept |
| `expired` | CJ stayed busy past the deadline | refunded |
| `interrupted` | death, arrest, cutscene, save load, game closed | refunded |
| `cancelled` | admin skip/clear, or calls switched off in game | refunded |
| `failed` | technical problem (`detail` says what) | refunded |
