import re
from io import BytesIO

from PIL import Image

from .registration import RegistrationError, require


PAIRING_CODE = re.compile(
    r"screenaxis-pair-v1:(?P<server_id>[a-f0-9]{32}):(?P<request_id>[a-f0-9]{32}):"
    r"(?P<code>[A-Z2-9]{3}-[A-Z2-9]{3}):(?P<verification>[a-f0-9]{24})"
)


def image(ticket, scale=4):
    import zxingcpp

    text = f"screenaxis-pair-v1:{ticket.server_id}:{ticket.request_id}:{ticket.code}:{ticket.verification}"
    require(PAIRING_CODE.fullmatch(text), "invalid_code")
    barcode = zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.QRCode, ec_level="M")
    return Image.fromarray(barcode.to_image(scale=scale))


def read(stream):
    import zxingcpp

    try:
        limit = 12 * 1024**2
        data = stream.read(limit + 1)
        require(len(data) <= limit, "invalid_qr")
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as photo:
            require(photo.width * photo.height <= 32_000_000 and not getattr(photo, "is_animated", False), "invalid_qr")
            photo.thumbnail((2048, 2048))
            found = zxingcpp.read_barcodes(photo.convert("L"), formats=zxingcpp.BarcodeFormat.QRCode)
        require(len(found) == 1, "invalid_qr")
        result = PAIRING_CODE.fullmatch(found[0].bytes.decode("ascii"))
        require(result, "invalid_qr")
        return result.groupdict()
    except (OSError, ValueError, RuntimeError, Image.DecompressionBombError):
        raise RegistrationError("invalid_qr") from None
