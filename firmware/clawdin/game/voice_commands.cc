#include "voice_commands.h"

#include <utility>

namespace clawdin {

namespace {

std::vector<VoiceCommand>& Commands() {
    static std::vector<VoiceCommand> commands;
    return commands;
}

float& Threshold() {
    static float threshold = 0.0f;
    return threshold;
}

VoiceCommandHandler& Handler() {
    static VoiceCommandHandler handler;
    return handler;
}

}  // namespace

void AddVoiceCommand(const std::string& phrase, const std::string& text, const std::string& action) {
    for (const VoiceCommand& c : Commands()) {
        if (c.phrase == phrase) return;
    }
    Commands().push_back(VoiceCommand{phrase, text, action});
}

const std::vector<VoiceCommand>& VoiceCommands() { return Commands(); }

void SetVoiceThreshold(float threshold) { Threshold() = threshold > 0.0f && threshold < 1.0f ? threshold : 0.0f; }

float VoiceThreshold() { return Threshold(); }

void SetVoiceCommandHandler(VoiceCommandHandler handler) { Handler() = std::move(handler); }

void DispatchVoiceCommand(const std::string& action) {
    if (Handler()) Handler()(action);
}

bool ParseSnakeDirection(const std::string& action, SnakeDir* dir) {
    if (action == "up") {
        *dir = SnakeDir::Up;
    } else if (action == "down") {
        *dir = SnakeDir::Down;
    } else if (action == "left") {
        *dir = SnakeDir::Left;
    } else if (action == "right") {
        *dir = SnakeDir::Right;
    } else {
        return false;
    }
    return true;
}

}  // namespace clawdin
