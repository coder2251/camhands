#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#include <openvr_driver.h>

#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>
#include <thread>

#pragma comment(lib, "ws2_32.lib")

#if defined(_WIN32)
#define HMD_DLL_EXPORT extern "C" __declspec(dllexport)
#else
#define HMD_DLL_EXPORT extern "C"
#endif

struct HandPacketState {
    bool detected = false;
    float px = 0.0f;
    float py = 1.2f;
    float pz = -0.5f;
    float trigger = 0.0f;
    bool trigger_click = false;
    float grip = 0.0f;
    bool grip_click = false;
    float stick_x = 0.0f;
    float stick_y = 0.0f;
    bool btn_a = false;
    bool btn_b = false;
    bool btn_stick_click = false;
    bool btn_menu = false;
};

struct SharedUdpState {
    std::mutex mtx;
    HandPacketState left;
    HandPacketState right;
};

static SharedUdpState g_udpState;

static bool ParseBoolKey(const std::string& obj, const char* key, bool defVal) {
    std::string pat = std::string("\"") + key + "\"";
    size_t pos = obj.find(pat);
    if (pos == std::string::npos) return defVal;
    pos = obj.find(':', pos + pat.size());
    if (pos == std::string::npos) return defVal;
    size_t valPos = obj.find_first_not_of(" \t\r\n", pos + 1);
    if (valPos == std::string::npos) return defVal;
    if (obj.compare(valPos, 4, "true") == 0) return true;
    if (obj.compare(valPos, 5, "false") == 0) return false;
    return defVal;
}

static float ParseFloatKey(const std::string& obj, const char* key, float defVal) {
    std::string pat = std::string("\"") + key + "\"";
    size_t pos = obj.find(pat);
    if (pos == std::string::npos) return defVal;
    pos = obj.find(':', pos + pat.size());
    if (pos == std::string::npos) return defVal;
    size_t valPos = obj.find_first_not_of(" \t\r\n", pos + 1);
    if (valPos == std::string::npos) return defVal;
    return static_cast<float>(std::strtod(obj.c_str() + valPos, nullptr));
}

static std::string ExtractObjectSlice(const std::string& json, const char* key) {
    std::string pat = std::string("\"") + key + "\"";
    size_t pos = json.find(pat);
    if (pos == std::string::npos) return "";
    size_t braceStart = json.find('{', pos + pat.size());
    if (braceStart == std::string::npos) return "";
    int depth = 0;
    for (size_t i = braceStart; i < json.size(); ++i) {
        if (json[i] == '{') ++depth;
        else if (json[i] == '}') {
            --depth;
            if (depth == 0) {
                return json.substr(braceStart, i - braceStart + 1);
            }
        }
    }
    return "";
}

static void ParseHandObject(const std::string& handJson, bool isLeft, HandPacketState& out) {
    if (handJson.empty()) return;
    out.detected = ParseBoolKey(handJson, "detected", false);
    out.trigger = ParseFloatKey(handJson, "trigger", 0.0f);
    out.trigger_click = ParseBoolKey(handJson, "trigger_click", false);
    out.grip = ParseFloatKey(handJson, "grip", 0.0f);
    out.grip_click = ParseBoolKey(handJson, "grip_click", false);
    out.btn_a = ParseBoolKey(handJson, "btn_a", false);
    out.btn_b = ParseBoolKey(handJson, "btn_b", false);
    out.btn_stick_click = ParseBoolKey(handJson, "btn_stick_click", false);
    out.btn_menu = ParseBoolKey(handJson, "btn_menu", false);

    std::string posSlice = ExtractObjectSlice(handJson, "position_m");
    if (!posSlice.empty()) {
        float x = ParseFloatKey(posSlice, "x", 0.0f);
        float y = ParseFloatKey(posSlice, "y", 0.0f);
        float z = ParseFloatKey(posSlice, "z", 0.8f);
        float sideOffset = isLeft ? -0.22f : 0.22f;
        out.px = sideOffset + x * 0.6f;
        out.py = 1.25f + y * 0.6f;
        out.pz = -0.35f - (z - 0.8f) * 0.4f;
    }

    std::string stickSlice = ExtractObjectSlice(handJson, "stick");
    if (!stickSlice.empty()) {
        out.stick_x = ParseFloatKey(stickSlice, "x", 0.0f);
        out.stick_y = ParseFloatKey(stickSlice, "y", 0.0f);
    }
}

class CamHandsController : public vr::ITrackedDeviceServerDriver {
public:
    CamHandsController(bool isLeft)
        : m_isLeft(isLeft),
          m_objectId(vr::k_unTrackedDeviceIndexInvalid),
          m_propContainer(vr::k_ulInvalidPropertyContainer) {}

    vr::EVRInitError Activate(uint32_t unObjectId) override {
        m_objectId = unObjectId;
        m_propContainer = vr::VRProperties()->TrackedDeviceToPropertyContainer(m_objectId);

        vr::VRProperties()->SetInt32Property(
            m_propContainer, vr::Prop_ControllerRoleHint_Int32,
            m_isLeft ? vr::TrackedControllerRole_LeftHand : vr::TrackedControllerRole_RightHand);
        vr::VRProperties()->SetStringProperty(
            m_propContainer, vr::Prop_ModelNumber_String,
            m_isLeft ? "CamHands Left" : "CamHands Right");
        vr::VRProperties()->SetStringProperty(
            m_propContainer, vr::Prop_RenderModelName_String,
            "vr_controller_vive_1_5");

        vr::VRDriverInput()->CreateScalarComponent(
            m_propContainer, "/input/trigger/value", &m_triggerVal,
            vr::VRScalarType_Absolute, vr::VRScalarUnits_NormalizedOneSided);
        vr::VRDriverInput()->CreateBooleanComponent(
            m_propContainer, "/input/trigger/click", &m_triggerClick);

        vr::VRDriverInput()->CreateScalarComponent(
            m_propContainer, "/input/grip/value", &m_gripVal,
            vr::VRScalarType_Absolute, vr::VRScalarUnits_NormalizedOneSided);
        vr::VRDriverInput()->CreateBooleanComponent(
            m_propContainer, "/input/grip/click", &m_gripClick);

        vr::VRDriverInput()->CreateScalarComponent(
            m_propContainer, "/input/joystick/x", &m_stickX,
            vr::VRScalarType_Absolute, vr::VRScalarUnits_NormalizedTwoSided);
        vr::VRDriverInput()->CreateScalarComponent(
            m_propContainer, "/input/joystick/y", &m_stickY,
            vr::VRScalarType_Absolute, vr::VRScalarUnits_NormalizedTwoSided);
        vr::VRDriverInput()->CreateBooleanComponent(
            m_propContainer, "/input/joystick/click", &m_stickClick);

        vr::VRDriverInput()->CreateBooleanComponent(
            m_propContainer, "/input/a/click", &m_btnA);
        vr::VRDriverInput()->CreateBooleanComponent(
            m_propContainer, "/input/b/click", &m_btnB);
        vr::VRDriverInput()->CreateBooleanComponent(
            m_propContainer, "/input/system/click", &m_btnMenu);

        return vr::VRInitError_None;
    }

    void Deactivate() override {
        m_objectId = vr::k_unTrackedDeviceIndexInvalid;
    }

    void EnterStandby() override {}
    void* GetComponent(const char* pchComponentNameAndVersion) override { return nullptr; }
    void DebugRequest(const char* pchRequest, char* pchResponseBuffer, uint32_t unResponseBufferSize) override {
        if (unResponseBufferSize > 0) pchResponseBuffer[0] = '\0';
    }

    vr::DriverPose_t GetPose() override {
        vr::DriverPose_t pose{};
        pose.qRotation = {1.0, 0.0, 0.0, 0.0};
        pose.vecDriverFromHeadTranslation[1] = 0.0;
        pose.poseTimeOffset = 0.0;
        pose.result = vr::TrackingResult_Running_OK;
        pose.poseIsValid = true;
        pose.deviceIsConnected = true;

        HandPacketState snap;
        {
            std::lock_guard<std::mutex> lock(g_udpState.mtx);
            snap = m_isLeft ? g_udpState.left : g_udpState.right;
        }
        pose.vecPosition[0] = snap.px;
        pose.vecPosition[1] = snap.py;
        pose.vecPosition[2] = snap.pz;
        return pose;
    }

    void RunFrame() {
        if (m_objectId == vr::k_unTrackedDeviceIndexInvalid) return;

        HandPacketState snap;
        {
            std::lock_guard<std::mutex> lock(g_udpState.mtx);
            snap = m_isLeft ? g_udpState.left : g_udpState.right;
        }

        vr::VRDriverInput()->UpdateScalarComponent(m_triggerVal, snap.trigger, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(m_triggerClick, snap.trigger_click, 0.0);
        vr::VRDriverInput()->UpdateScalarComponent(m_gripVal, snap.grip, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(m_gripClick, snap.grip_click, 0.0);

        vr::VRDriverInput()->UpdateScalarComponent(m_stickX, snap.stick_x, 0.0);
        vr::VRDriverInput()->UpdateScalarComponent(m_stickY, snap.stick_y, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(m_stickClick, snap.btn_stick_click, 0.0);

        vr::VRDriverInput()->UpdateBooleanComponent(m_btnA, snap.btn_a, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(m_btnB, snap.btn_b, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(m_btnMenu, snap.btn_menu, 0.0);

        vr::VRServerDriverHost()->TrackedDevicePoseUpdated(
            m_objectId, GetPose(), sizeof(vr::DriverPose_t));
    }

    uint32_t GetObjectId() const { return m_objectId; }

private:
    bool m_isLeft;
    vr::TrackedDeviceIndex_t m_objectId;
    vr::PropertyContainerHandle_t m_propContainer;

    vr::VRInputComponentHandle_t m_triggerVal = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t m_triggerClick = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t m_gripVal = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t m_gripClick = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t m_stickX = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t m_stickY = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t m_stickClick = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t m_btnA = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t m_btnB = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t m_btnMenu = vr::k_ulInvalidInputComponentHandle;
};

class CamHandsServerDriver : public vr::IServerTrackedDeviceProvider {
public:
    vr::EVRInitError Init(vr::IVRDriverContext* pDriverContext) override {
        VR_INIT_SERVER_DRIVER_CONTEXT(pDriverContext);

        vr::VRServerDriverHost()->TrackedDeviceAdded(
            "camhands_left", vr::TrackedDeviceClass_Controller, &m_left);
        vr::VRServerDriverHost()->TrackedDeviceAdded(
            "camhands_right", vr::TrackedDeviceClass_Controller, &m_right);

        m_running.store(true);
        m_udpThread = std::thread(&CamHandsServerDriver::UdpLoop, this);
        return vr::VRInitError_None;
    }

    void Cleanup() override {
        m_running.store(false);
        if (m_udpThread.joinable()) {
            m_udpThread.join();
        }
        VR_CLEANUP_SERVER_DRIVER_CONTEXT();
    }

    const char* const* GetInterfaceVersions() override { return vr::k_InterfaceVersions; }
    void RunFrame() override {
        m_left.RunFrame();
        m_right.RunFrame();
    }
    bool ShouldBlockStandbyMode() override { return false; }
    void EnterStandby() override {}
    void LeaveStandby() override {}

private:
    void UdpLoop() {
        WSADATA wsaData{};
        if (WSAStartup(MAKEWORD(2, 2), &wsaData) != 0) return;

        SOCKET sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (sock == INVALID_SOCKET) {
            WSACleanup();
            return;
        }

        u_long nonBlocking = 1;
        ioctlsocket(sock, FIONBIO, &nonBlocking);

        sockaddr_in addr{};
        addr.sin_family = AF_INET;
        addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        addr.sin_port = htons(27015);

        if (bind(sock, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) == SOCKET_ERROR) {
            closesocket(sock);
            WSACleanup();
            return;
        }

        char buf[4096];
        while (m_running.load()) {
            sockaddr_in from{};
            int fromLen = sizeof(from);
            int bytes = recvfrom(sock, buf, sizeof(buf) - 1, 0,
                                 reinterpret_cast<sockaddr*>(&from), &fromLen);
            if (bytes > 0) {
                buf[bytes] = '\0';
                std::string json(buf, bytes);
                HandPacketState nextLeft, nextRight;
                ParseHandObject(ExtractObjectSlice(json, "left"), true, nextLeft);
                ParseHandObject(ExtractObjectSlice(json, "right"), false, nextRight);

                std::lock_guard<std::mutex> lock(g_udpState.mtx);
                g_udpState.left = nextLeft;
                g_udpState.right = nextRight;
            } else {
                Sleep(5);
            }
        }

        closesocket(sock);
        WSACleanup();
    }

    CamHandsController m_left{true};
    CamHandsController m_right{false};
    std::atomic<bool> m_running{false};
    std::thread m_udpThread;
};

static CamHandsServerDriver g_serverDriver;

HMD_DLL_EXPORT void* HmdDriverFactory(const char* pInterfaceName, int* pReturnCode) {
    if (std::strcmp(vr::IServerTrackedDeviceProvider_Version, pInterfaceName) == 0) {
        if (pReturnCode) *pReturnCode = vr::VRInitError_None;
        return &g_serverDriver;
    }
    if (pReturnCode) *pReturnCode = vr::VRInitError_Init_InterfaceNotFound;
    return nullptr;
}
