#include <unity.h>
#include <stdint.h>
#include "palette.h"

void setUp(void) {}
void tearDown(void) {}

// Hardware bitwise RGB565 conversion formula:
// rgb565 = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
static inline uint16_t compute_rgb565(uint8_t r, uint8_t g, uint8_t b) {
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3);
}

void test_rgb565_void_obsidian() {
    // #0D1117
    TEST_ASSERT_EQUAL_HEX16(compute_rgb565(0x0D, 0x11, 0x17), C_VOID_OBSIDIAN);
}

void test_rgb565_vault_slate() {
    // #1E2630
    TEST_ASSERT_EQUAL_HEX16(compute_rgb565(0x1E, 0x26, 0x30), C_VAULT_SLATE);
}

void test_rgb565_fairy_moss() {
    // #22C55E
    TEST_ASSERT_EQUAL_HEX16(compute_rgb565(0x22, 0xC5, 0x5E), C_FAIRY_MOSS);
}

void test_rgb565_runic_cyan() {
    // #38BDF8
    TEST_ASSERT_EQUAL_HEX16(compute_rgb565(0x38, 0xBD, 0xF8), C_RUNIC_CYAN);
}

void test_rgb565_vault_gold() {
    // #F59E0B
    TEST_ASSERT_EQUAL_HEX16(compute_rgb565(0xF5, 0x9E, 0x0B), C_VAULT_GOLD);
}

void test_rgb565_hearth_red() {
    // #EF4444
    TEST_ASSERT_EQUAL_HEX16(compute_rgb565(0xEF, 0x44, 0x44), C_HEARTH_RED);
}

void test_rgb565_parchment() {
    // #F8FAFC
    TEST_ASSERT_EQUAL_HEX16(compute_rgb565(0xF8, 0xFA, 0xFC), C_PARCHMENT);
}

void test_rgb565_stone_ash() {
    // #64748B
    TEST_ASSERT_EQUAL_HEX16(compute_rgb565(0x64, 0x74, 0x8B), C_STONE_ASH);
}

void test_rgb565_black_and_white() {
    // #000000 and #FFFFFF
    TEST_ASSERT_EQUAL_HEX16(compute_rgb565(0x00, 0x00, 0x00), C_BLACK);
    TEST_ASSERT_EQUAL_HEX16(compute_rgb565(0xFF, 0xFF, 0xFF), C_WHITE);
}

int main(int argc, char **argv) {
    UNITY_BEGIN();
    RUN_TEST(test_rgb565_void_obsidian);
    RUN_TEST(test_rgb565_vault_slate);
    RUN_TEST(test_rgb565_fairy_moss);
    RUN_TEST(test_rgb565_runic_cyan);
    RUN_TEST(test_rgb565_vault_gold);
    RUN_TEST(test_rgb565_hearth_red);
    RUN_TEST(test_rgb565_parchment);
    RUN_TEST(test_rgb565_stone_ash);
    RUN_TEST(test_rgb565_black_and_white);
    return UNITY_END();
}
