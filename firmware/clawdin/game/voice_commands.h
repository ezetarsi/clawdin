// Extra phrases for xiaozhi's MultiNet wake word: other ways to wake Clawdin
// up ("claudito") and la viborita's voice commands ("arriba", "izquierda"...).
//
// xiaozhi's CustomWakeWord only knows the one phrase of CONFIG_CUSTOM_WAKE_WORD.
// tools/install_into_xiaozhi.py patches it so that, when this header is on the
// include path, it also listens for every phrase added here, and hands the
// action of any phrase that is not "wake" to DispatchVoiceCommand() instead of
// waking up (detection keeps running). The board adds its phrases in its
// constructor, before the audio service starts.
//
// Phrases are English text: MultiNet7 (mn7_en) turns them into phonemes, so
// Spanish words go spelled the way an English reader would say them.
#pragma once

#include <functional>
#include <string>
#include <vector>

#include "snake_game.h"

namespace clawdin {

struct VoiceCommand {
    std::string phrase;  // what MultiNet listens for ("ah ree bah")
    std::string text;    // for "wake": what xiaozhi sends to the server
    std::string action;  // "wake", or what DispatchVoiceCommand gets
};

void AddVoiceCommand(const std::string& phrase, const std::string& text, const std::string& action);
const std::vector<VoiceCommand>& VoiceCommands();

// MultiNet's detection threshold for every phrase (the config's
// CONFIG_CUSTOM_WAKE_WORD_THRESHOLD lives in the assets, which only change
// over USB). 0 keeps the config's. Set it before the audio service starts.
void SetVoiceThreshold(float threshold);
float VoiceThreshold();

// Runs on the audio task: keep it short (no locks the audio could wait on).
using VoiceCommandHandler = std::function<void(const std::string& action)>;
void SetVoiceCommandHandler(VoiceCommandHandler handler);
void DispatchVoiceCommand(const std::string& action);

// La viborita's actions: "up", "down", "left", "right".
bool ParseSnakeDirection(const std::string& action, SnakeDir* dir);

}  // namespace clawdin
