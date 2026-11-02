// The settings Clawdin Studio changes, in one place: the board's MCP tools and
// the Studio long-poll (studio_sync_esp.cc) both call these, so a change made
// through either path does exactly the same thing.
//
// Call them from xiaozhi's main task (an MCP tool callback, or
// Application::Schedule): volume and brightness go through the same codec and
// backlight objects that xiaozhi's own tools use.
#pragma once

#include <string>

namespace clawdin {
class ClawdinFaceDisplay;

namespace device_settings {

// Night hours from NVS ("clawdin": night_start, night_end), or the director's
// defaults (23 to 8). Call once at boot, after the display exists.
void RestoreNightHours(ClawdinFaceDisplay* display);

// 0-23 each; the same hour twice turns the night off. Saved in NVS.
void SetNightHours(ClawdinFaceDisplay* display, int start_hour, int end_hour);

// Like xiaozhi's self.audio_speaker.set_volume and self.screen.set_brightness.
// false if the board has no codec / backlight.
bool SetVolume(int volume);
bool SetBrightness(int brightness);

// Office (false) or drama (true); saved in NVS by the display.
void SetDramaMode(ClawdinFaceDisplay* display, bool drama);

// Saved WiFi networks (esp-wifi-connect's SsidManager). "" if it worked, or a
// short English reason (it ends up in the Studio). Never logs the password.
std::string AddWifi(const std::string& ssid, const std::string& password);
std::string RemoveWifi(const std::string& ssid);

// self.clawdin.get_settings: {"version", "drama_mode", "night": {"start_hour",
// "end_hour"}, "wifi_saved": [names]} (no passwords).
std::string SettingsJson(ClawdinFaceDisplay* display);

// self.get_device_status of xiaozhi (volume, brightness, battery, network).
std::string DeviceStatusJson();

// Reboots like xiaozhi's self.reboot: from the main task, a second later.
void RebootSoon();

}  // namespace device_settings
}  // namespace clawdin
