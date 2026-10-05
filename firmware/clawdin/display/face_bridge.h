// FaceBridge: applies GestureDirector commands to clawdin::FaceEngine.
//
// Pure C++17 (no ESP-IDF) so it can be tested on the host with the real face
// engine. It handles the engine's semantics:
//   - setBase() returns false for unknown ids and for one-shot ids: try the
//     command's fallback.
//   - play() with a persistent id would change the base: one-shots and their
//     fallbacks are only played when FaceEngine::gestureIsOneShot() says so.
//   - setBase() never cuts a running one-shot. For an interrupting base (a
//     prompt during a celebration) the bridge plays 'toque' (0.25 s), which
//     replaces the running one-shot and then shows the new base.
//   - one-shots with 'after' (aprobado -> trabajando, risa -> reposo...) move
//     the engine's base by themselves: after each frame the bridge puts the
//     director's base back when they differ.
#pragma once

#include <cstdint>

#include "clawdin_face.h"
#include "gesture_director.h"

namespace clawdin {

class FaceBridge {
public:
    explicit FaceBridge(FaceEngine* face) : face_(face) {}

    // Applies one director command. Returns false if neither the id nor the
    // fallback exist in the engine (the command is skipped).
    bool Apply(const FaceCommand& cmd, uint32_t now_ms);

    // Call right after FaceEngine::render(): reports the one-shot state to the
    // director and re-asserts the base if the engine drifted.
    void AfterRender(GestureDirector* director, uint32_t now_ms);

    const char* applied_base() const { return applied_base_ ? applied_base_ : ""; }
    int skipped() const { return skipped_; }
    const char* last_skipped() const { return last_skipped_ ? last_skipped_ : ""; }

private:
    FaceEngine* face_;
    const char* applied_base_ = nullptr;
    int skipped_ = 0;
    const char* last_skipped_ = nullptr;
};

}  // namespace clawdin
