# Third-party notices

The [MIT license](LICENSE) covers original gsm-sa code. Dependencies and optional models use their own terms.

| Component | Terms |
| --- | --- |
| miniaudio 0.11.22 | Public domain or MIT-0, with both notices in [miniaudio.h](plugin/third_party/miniaudio.h) |
| JSON for Modern C++ 3.11.3 | MIT, with its [license included](plugin/third_party/nlohmann/LICENSE.MIT) |
| plugin-sdk | External build dependency under the [plugin-sdk license](https://github.com/DK22Pac/plugin-sdk/blob/15f15b60bbf74c106e1b496ff92c98764abf4605/LICENSE) |
| XTTS-v2 | Optional model under the [Coqui Public Model License](https://huggingface.co/coqui/XTTS-v2/blob/main/LICENSE.txt), which restricts use of the model and its outputs to non-commercial purposes |
| Chatterbox Multilingual | Optional backend, distributed upstream by [Chatterbox](https://github.com/resemble-ai/chatterbox) with a separate [model card](https://huggingface.co/ResembleAI/chatterbox) |

The local voice tools use [gta-reversed](https://github.com/gta-reversed/gta-reversed) as a C++ interoperability reference and can fetch audio event names and GTA Wiki transcripts for local processing. Game assets and transcripts remain subject to the terms of their respective rights holders.
