#include "face_bridge.h"

#include <cstring>

namespace clawdin {

bool FaceBridge::Apply(const FaceCommand& cmd, uint32_t now_ms) {
    if (face_ == nullptr || cmd.id == nullptr) {
        return false;
    }
    switch (cmd.type) {
        case CommandType::SetBase: {
            const char* id = cmd.id;
            bool ok = face_->setBase(id, now_ms);
            if (!ok && cmd.fallback != nullptr) {
                id = cmd.fallback;
                ok = face_->setBase(id, now_ms);
            }
            if (!ok) {
                skipped_++;
                last_skipped_ = cmd.id;
                return false;
            }
            applied_base_ = id;
            if (cmd.interrupt && face_->isOneShotPlaying()) {
                face_->play(gid::kToque, now_ms);
            }
            return true;
        }
        case CommandType::PlayOneShot: {
            bool ok = FaceEngine::gestureIsOneShot(cmd.id) && face_->play(cmd.id, now_ms);
            if (!ok && cmd.fallback != nullptr && FaceEngine::gestureIsOneShot(cmd.fallback)) {
                ok = face_->play(cmd.fallback, now_ms);
            }
            if (!ok) {
                skipped_++;
                last_skipped_ = cmd.id;
            }
            return ok;
        }
        case CommandType::Tap:
            face_->tap(cmd.x, cmd.y, now_ms);
            return true;
    }
    return false;
}

void FaceBridge::AfterRender(GestureDirector* director, uint32_t now_ms) {
    if (face_ == nullptr) {
        return;
    }
    const bool playing = face_->isOneShotPlaying();
    if (director != nullptr) {
        director->OnFaceStatus(playing, now_ms);
    }
    if (!playing && applied_base_ != nullptr) {
        const char* engine_base = face_->baseId();
        if (engine_base == nullptr || std::strcmp(engine_base, applied_base_) != 0) {
            face_->setBase(applied_base_, now_ms);
        }
    }
}

}  // namespace clawdin
