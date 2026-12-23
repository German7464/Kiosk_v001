package org.screenaxis.client.lab;

import com.google.zxing.BarcodeFormat;
import com.google.zxing.EncodeHintType;
import com.google.zxing.WriterException;
import com.google.zxing.common.BitMatrix;
import com.google.zxing.qrcode.QRCodeWriter;
import com.google.zxing.qrcode.decoder.ErrorCorrectionLevel;

import java.util.Map;

final class PairingQr {
    static int[] render(String server, String request, String code, String verification, int side) throws WriterException {
        if (!server.matches("[a-f0-9]{32}") || !request.matches("[a-f0-9]{32}") ||
                !code.matches("[A-Z2-9]{3}-[A-Z2-9]{3}") || !verification.matches("[a-f0-9]{24}") ||
                side < 128 || side > 1024) throw new IllegalArgumentException();
        String payload = String.join(":", "screenaxis-pair-v1", server, request, code, verification);
        BitMatrix qr = new QRCodeWriter().encode(payload, BarcodeFormat.QR_CODE, side, side,
            Map.of(EncodeHintType.ERROR_CORRECTION, ErrorCorrectionLevel.M));
        int[] pixels = new int[side * side];
        for (int y = 0; y < side; y++) {
            for (int x = 0; x < side; x++) pixels[y * side + x] = qr.get(x, y) ? 0xff000000 : 0xffffffff;
        }
        return pixels;
    }
}
