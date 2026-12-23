package org.screenaxis.client.lab;

public final class ExitCodeTest {
    public static void main(String[] args) throws Exception {
        String id = "1a".repeat(16);
        String verifier = "a53749cec0712cfd1dd5da721ba47b0206a92d085dce264db9f2bc35a6cf4fea";
        if (!ExitCode.valid("0123456789012345".toCharArray(), id, verifier)
                || ExitCode.valid("0123456789012346".toCharArray(), id, verifier)
                || ExitCode.valid("12345".toCharArray(), id, verifier)
                || ExitCode.valid("012345678901234X".toCharArray(), id, verifier)) throw new AssertionError();
        if (ExitCode.delay(0) != 0 || ExitCode.delay(2) != 0 || ExitCode.delay(3) != 10
                || ExitCode.delay(6) != 60 || ExitCode.delay(99) != 3600) throw new AssertionError();
        System.out.println("Kiosk exit server compatibility and backoff passed");
    }
}
