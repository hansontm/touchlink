"""ZLL / Touchlink constants. Verified against zigbee-herdsman (zspec/zcl)."""

from enum import IntEnum

ZLL_PROFILE_ID = 0xC05E
ZHA_PROFILE_ID = 0x0104
ZLL_COMMISSIONING_CLUSTER = 0x1000
COLOR_CONTROL_CLUSTER = 0x0300
MOVE_TO_COLOR = 0x07  # Only on Color Control. On Commissioning this would be a reset!
RED_X = 0xA000
RED_Y = 0x5000

ZLL_CHANNELS = (11, 15, 20, 25)

# Full scan order used by zigbee-herdsman touchlink: ZLL channels first, then the rest.
SCAN_CHANNELS = (11, 15, 20, 25, 12, 13, 14, 16, 17, 18, 19, 21, 22, 23, 24, 26)

# ZCL frame control used by herdsman for touchlink frames:
# specific (0x01) | disable default response (0x10)
ZCL_FC_TOUCHLINK = 0x11

# Scan Request info bytes as sent by zigbee-herdsman
SCAN_REQUEST_ZIGBEE_INFO = 0x04
SCAN_REQUEST_TOUCHLINK_INFO = 0x12  # link initiator | address assignment capable

# ZLL Information bitmap bits
ZLL_INFO_FACTORY_NEW = 0x01
ZLL_INFO_ADDR_ASSIGN = 0x02
ZLL_INFO_LINK_INITIATOR = 0x10
ZLL_INFO_LINK_PRIORITY = 0x20
ZLL_INFO_LINK_SECONDARY = 0x40
ZLL_INFO_LINK_TERTIARY = 0x80

IDENTIFY_SECONDS = 5  # ZHA Identify (cluster 0x0003)
TOUCHLINK_IDENTIFY_DURATION = 0xFFFF  # ZLL: use the target's default duration


class ZllCommand(IntEnum):
    """ZLL Commissioning cluster command IDs (per zigbee-herdsman)."""

    SCAN_REQUEST = 0x00
    SCAN_RESPONSE = 0x01
    DEVICE_INFO_REQUEST = 0x02
    DEVICE_INFO_RESPONSE = 0x03
    IDENTIFY_REQUEST = 0x06
    RESET_TO_FACTORY_NEW_REQUEST = 0x07
    NETWORK_START_REQUEST = 0x10
    NETWORK_START_RESPONSE = 0x11
    NETWORK_JOIN_ROUTER_REQUEST = 0x12
    NETWORK_JOIN_ROUTER_RESPONSE = 0x13
    NETWORK_JOIN_END_DEVICE_REQUEST = 0x14
    NETWORK_JOIN_END_DEVICE_RESPONSE = 0x15
    NETWORK_UPDATE_REQUEST = 0x16
    GET_GROUP_IDENTIFIERS = 0x41
    GET_ENDPOINT_LIST = 0x42
