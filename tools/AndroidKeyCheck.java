import java.awt.GridLayout;
import java.io.IOException;
import javax.swing.JCheckBox;
import javax.swing.JLabel;
import javax.swing.JOptionPane;
import javax.swing.JPanel;
import javax.swing.JPasswordField;
import javax.swing.SwingUtilities;
import javax.swing.UIManager;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.cert.X509Certificate;
import java.security.interfaces.RSAPrivateKey;
import java.security.interfaces.RSAPublicKey;
import java.time.Duration;
import java.util.Arrays;
import java.util.HexFormat;
import javax.security.auth.x500.X500Principal;

class AndroidKeyCheck {
    static String inspect(Path path, String alias, char[] password) throws Exception {
        KeyStore store = KeyStore.getInstance("PKCS12");
        try (var source = Files.newInputStream(path, LinkOption.NOFOLLOW_LINKS)) {
            store.load(source, password);
        }
        if (store.size() != 1 || !store.aliases().nextElement().equals(alias)
                || !store.entryInstanceOf(alias, KeyStore.PrivateKeyEntry.class)
                || store.getCertificateChain(alias).length != 1) {
            throw new IllegalStateException();
        }
        var cert = (X509Certificate) store.getCertificate(alias);
        cert.checkValidity();
        cert.verify(cert.getPublicKey());
        var start = cert.getNotBefore().toInstant();
        var end = cert.getNotAfter().toInstant();
        if (!cert.getSubjectX500Principal().equals(new X500Principal("CN=SCREEN AXIS"))
                || !cert.getIssuerX500Principal().equals(cert.getSubjectX500Principal())
                || Duration.between(start, end).toDays() < 10000
                || !cert.getSigAlgName().equalsIgnoreCase("SHA384withRSA")
                || !(cert.getPublicKey() instanceof RSAPublicKey pub)
                || pub.getModulus().bitLength() < 3072
                || !(store.getKey(alias, password) instanceof RSAPrivateKey key)
                || !key.getModulus().equals(pub.getModulus())) {
            throw new IllegalStateException();
        }
        String fingerprint = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(cert.getEncoded()));
        return String.join(" ", alias, "PrivateKeyEntry", "RSA", Integer.toString(pub.getModulus().bitLength()),
                           start.toString(), end.toString(), fingerprint);
    }

    static void generate(Path path, String alias, char[] password) throws Exception {
        Path tool = Path.of(System.getProperty("java.home"), "bin", "keytool.exe");
        if (Files.exists(path, LinkOption.NOFOLLOW_LINKS)) throw new IOException();
        Files.createFile(path.resolveSibling("generation.started"));
        Process task = new ProcessBuilder(tool.toString(), "-J-XX:-CreateCoredumpOnCrash", "-genkeypair",
                "-alias", alias, "-keystore", path.toString(), "-storetype", "PKCS12", "-keyalg", "RSA",
                "-keysize", "3072", "-validity", "10000", "-sigalg", "SHA384withRSA", "-dname", "CN=SCREEN AXIS")
                .redirectOutput(ProcessBuilder.Redirect.DISCARD).redirectError(ProcessBuilder.Redirect.DISCARD).start();
        try {
            try (var stream = task.getOutputStream()) {
                for (int i = 0; i < 2; i++) {
                    for (char c : password) stream.write(c);
                    stream.write('\n');
                }
            }
            if (!task.waitFor(120, java.util.concurrent.TimeUnit.SECONDS) || task.exitValue() != 0) {
                throw new IOException();
            }
        } finally {
            if (task.isAlive()) task.destroyForcibly();
        }
    }

    static JPasswordField field() {
        var input = new JPasswordField(32);
        input.setTransferHandler(null);
        input.enableInputMethods(false);
        return input;
    }

    static char[] prompt(boolean create) {
        while (true) {
            var form = new JPanel(new GridLayout(0, 1, 0, 6));
            var first = field();
            var repeat = field();
            form.add(new JLabel(create ? "Создание ключа Android для SCREEN AXIS" : "Проверка ключа Android для SCREEN AXIS"));
            form.add(new JLabel(create ? "16–128 символов. Латинские буквы, цифры и знаки без пробелов." : "Введите пароль хранилища PKCS12."));
            form.add(first);
            if (create) {
                form.add(new JLabel("Повторите пароль"));
                form.add(repeat);
                form.add(new JLabel("Сохраните пароль в личном менеджере отдельно от копии."));
            }
            var reveal = new JCheckBox("Показать пароль");
            char mask = first.getEchoChar();
            reveal.addItemListener(event -> {
                first.setEchoChar(reveal.isSelected() ? (char) 0 : mask);
                repeat.setEchoChar(reveal.isSelected() ? (char) 0 : mask);
            });
            form.add(reveal);
            Object[] choices = {create ? "Создать ключ" : "Проверить", "Отмена"};
            var pane = new JOptionPane(form, JOptionPane.PLAIN_MESSAGE, JOptionPane.OK_CANCEL_OPTION, null, choices, choices[0]);
            var dialog = pane.createDialog("SCREEN AXIS · Android");
            dialog.addWindowFocusListener(new java.awt.event.WindowAdapter() {
                public void windowLostFocus(java.awt.event.WindowEvent event) {
                    reveal.setSelected(false);
                }
            });
            SwingUtilities.invokeLater(first::requestFocusInWindow);
            dialog.setVisible(true);
            reveal.setSelected(false);
            int choice = choices[0].equals(pane.getValue()) ? 0 : 1;
            dialog.dispose();
            char[] password = first.getPassword();
            char[] confirmation = repeat.getPassword();
            first.setText("");
            repeat.setText("");
            try {
                boolean valid = !create || password.length >= 16 && password.length <= 128 && Arrays.equals(password, confirmation);
                for (char c : password) if (c < 33 || c > 126) valid = false;
                if (choice == 0 && valid && password.length > 0) return password;
                Arrays.fill(password, '\0');
                if (choice != 0) return null;
                JOptionPane.showMessageDialog(null, "Проверьте длину, раскладку и совпадение паролей.");
            } finally {
                Arrays.fill(confirmation, '\0');
            }
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 4) System.exit(2);
        boolean create = args[3].equals("setup");
        UIManager.setLookAndFeel(UIManager.getSystemLookAndFeelClassName());
        final char[][] result = new char[1][];
        SwingUtilities.invokeAndWait(() -> result[0] = prompt(create));
        char[] password = result[0];
        if (password == null) System.exit(2);
        int status = 0;
        try {
            var path = Path.of(args[0]);
            if (create) generate(path, args[1], password);
            String certificate = inspect(path, args[1], password);
            Files.writeString(Path.of(args[2]), certificate, StandardOpenOption.CREATE_NEW);
        } catch (Exception failed) {
            status = 1;
        } finally {
            Arrays.fill(password, '\0');
        }
        System.exit(status);
    }
}
