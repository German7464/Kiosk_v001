package org.screenaxis.client.lab;

import com.google.zxing.BinaryBitmap;
import com.google.zxing.RGBLuminanceSource;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;

public final class PairingQrTest {
    public static void main(String[] args) throws Exception {
        String server = "28".repeat(16);
        String request = "45".repeat(16);
        String verification = "ca".repeat(12);
        String expected = "screenaxis-pair-v1:" + server + ":" + request + ":ABC-234:" + verification;
        for (int size : new int[]{192, 360, 512}) {
            int[] pixels = PairingQr.render(server, request, "ABC-234", verification, size);
            RGBLuminanceSource source = new RGBLuminanceSource(size, size, pixels);
            BinaryBitmap image = new BinaryBitmap(new HybridBinarizer(source));
            if (!new QRCodeReader().decode(image).getText().equals(expected)) throw new AssertionError();
        }
        try {
            PairingQr.render(server, request, "ABC-234", verification + ":url", 256);
            throw new AssertionError();
        } catch (IllegalArgumentException expectedError) {}
        System.out.println("Pairing QR round trips passed");
    }
}
