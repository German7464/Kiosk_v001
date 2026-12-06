PRODUCT_NAME = "SCREEN AXIS"
LEGACY_DEFAULT_TITLE = "Kiosk_v001"
BRAND_ICON = "img/screen-axis.png"
WINDOWS_ICON = "img/screen-axis.ico"


def site_title(value):
    return PRODUCT_NAME if not value or value == LEGACY_DEFAULT_TITLE else value
