// Compiles the miniaudio implementation once. Only playback + decoding is needed.
#define MINIAUDIO_IMPLEMENTATION
#define MA_NO_ENCODING
#define MA_NO_GENERATION
#pragma warning(push, 0)
#include "miniaudio.h"
#pragma warning(pop)
