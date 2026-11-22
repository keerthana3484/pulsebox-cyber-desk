#include <unity.h>
#include "transport_arbiter.h"
#include "nvs_storage.h"

void setUp(void) {
    // set stuff up here
}

void tearDown(void) {
    // clean stuff up here
}

// ---------------------------------------------------------------------------
// 1. Transport Priority Arbitration Tests
// ---------------------------------------------------------------------------

void test_arbitration_usb_preferred_when_both_active(void) {
    // When both USB Serial and Wi-Fi WebSocket are connected,
    // USB Serial must be preferred.
    ActiveTransport active = TransportArbiter::arbitrate(true, true);
    TEST_ASSERT_EQUAL_INT(TRANSPORT_SERIAL, active);
}

void test_arbitration_usb_only(void) {
    ActiveTransport active = TransportArbiter::arbitrate(true, false);
    TEST_ASSERT_EQUAL_INT(TRANSPORT_SERIAL, active);
}

void test_arbitration_wifi_when_usb_unplugged(void) {
    // When USB is unplugged/inactive but Wi-Fi WebSocket is connected,
    // transport must gracefully arbitrate to Wi-Fi.
    ActiveTransport active = TransportArbiter::arbitrate(false, true);
    TEST_ASSERT_EQUAL_INT(TRANSPORT_WIFI, active);
}

void test_arbitration_none_when_both_disconnected(void) {
    ActiveTransport active = TransportArbiter::arbitrate(false, false);
    TEST_ASSERT_EQUAL_INT(TRANSPORT_NONE, active);
}

// ---------------------------------------------------------------------------
// 2. Exponential Backoff Timer Tests (Injected Clock)
// ---------------------------------------------------------------------------

void test_backoff_initial_state(void) {
    BackoffTimer timer(1000, 30000);
    TEST_ASSERT_EQUAL_UINT32(1000, timer.getDelayMs());
    // On fresh boot, first attempt is immediately allowed
    TEST_ASSERT_TRUE(timer.shouldAttempt(100));
}

void test_backoff_doubling_sequence(void) {
    BackoffTimer timer(1000, 30000);

    // Initial attempt fails at t = 1000ms
    timer.recordFailure(1000);
    TEST_ASSERT_EQUAL_UINT32(2000, timer.getDelayMs());

    // At t = 2000ms (1000ms elapsed since failure), should NOT attempt yet
    TEST_ASSERT_FALSE(timer.shouldAttempt(2000));
    // At t = 3000ms (2000ms elapsed), should attempt
    TEST_ASSERT_TRUE(timer.shouldAttempt(3000));

    // Next failure at t = 3000ms
    timer.recordFailure(3000);
    TEST_ASSERT_EQUAL_UINT32(4000, timer.getDelayMs());

    // Next failure at t = 7000ms
    timer.recordFailure(7000);
    TEST_ASSERT_EQUAL_UINT32(8000, timer.getDelayMs());

    // Next failure at t = 15000ms
    timer.recordFailure(15000);
    TEST_ASSERT_EQUAL_UINT32(16000, timer.getDelayMs());

    // Next failure at t = 31000ms -> doubles to 32000, capped at 30000ms
    timer.recordFailure(31000);
    TEST_ASSERT_EQUAL_UINT32(30000, timer.getDelayMs());

    // Subsequent failures remain capped at 30000ms
    timer.recordFailure(61000);
    TEST_ASSERT_EQUAL_UINT32(30000, timer.getDelayMs());
}

void test_backoff_reset_on_success(void) {
    BackoffTimer timer(1000, 30000);
    timer.recordFailure(1000);
    timer.recordFailure(3000);
    TEST_ASSERT_EQUAL_UINT32(4000, timer.getDelayMs());

    // Successful connection resets delay back to 1000ms
    timer.recordSuccess();
    TEST_ASSERT_EQUAL_UINT32(1000, timer.getDelayMs());
    TEST_ASSERT_TRUE(timer.shouldAttempt(3001));
}

// ---------------------------------------------------------------------------
// 3. NVS Wi-Fi Credentials vs Token Isolation Tests
// ---------------------------------------------------------------------------

void test_nvs_wifi_clear_preserves_token(void) {
    NVSStorage storage;
    TEST_ASSERT_TRUE(storage.begin());

    // 1. Establish pairing token
    const std::string pairedToken = "c0ffee1234567890abcdef1234567890";
    TEST_ASSERT_TRUE(storage.setToken(pairedToken));
    TEST_ASSERT_TRUE(storage.isPaired());
    TEST_ASSERT_EQUAL_STRING(pairedToken.c_str(), storage.getToken().c_str());

    // 2. Store Wi-Fi credentials and fallback IP
    storage.setWifiCredentials("Office-2.4G", "SecretWiFiPass");
    storage.setLastKnownBackendIp("192.168.1.120");

    TEST_ASSERT_TRUE(storage.hasStoredWifiCredentials());
    TEST_ASSERT_EQUAL_STRING("Office-2.4G", storage.getWifiSSID().c_str());
    TEST_ASSERT_EQUAL_STRING("SecretWiFiPass", storage.getWifiPassword().c_str());
    TEST_ASSERT_EQUAL_STRING("192.168.1.120", storage.getLastKnownBackendIp().c_str());

    // 3. User resets Wi-Fi (5s corner hold or #CLEAR_WIFI command)
    storage.clearWifiCredentials();

    // 4. Verify Wi-Fi and fallback IP are erased
    TEST_ASSERT_FALSE(storage.hasStoredWifiCredentials());
    TEST_ASSERT_EQUAL_STRING("", storage.getWifiSSID().c_str());
    TEST_ASSERT_EQUAL_STRING("", storage.getWifiPassword().c_str());
    TEST_ASSERT_EQUAL_STRING("", storage.getLastKnownBackendIp().c_str());

    // 5. CRITICAL: Pairing token MUST NOT be erased or affected
    TEST_ASSERT_TRUE(storage.isPaired());
    TEST_ASSERT_EQUAL_STRING(pairedToken.c_str(), storage.getToken().c_str());

    // 6. Explicit token clear
    storage.clearToken();
    TEST_ASSERT_FALSE(storage.isPaired());
}

// ---------------------------------------------------------------------------
// Unity Test Runner Entrypoint
// ---------------------------------------------------------------------------

int main(int argc, char **argv) {
    UNITY_BEGIN();

    // Transport arbitration
    RUN_TEST(test_arbitration_usb_preferred_when_both_active);
    RUN_TEST(test_arbitration_usb_only);
    RUN_TEST(test_arbitration_wifi_when_usb_unplugged);
    RUN_TEST(test_arbitration_none_when_both_disconnected);

    // Backoff timer
    RUN_TEST(test_backoff_initial_state);
    RUN_TEST(test_backoff_doubling_sequence);
    RUN_TEST(test_backoff_reset_on_success);

    // NVS storage isolation
    RUN_TEST(test_nvs_wifi_clear_preserves_token);

    return UNITY_END();
}

