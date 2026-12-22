import java.awt.Color;
import java.awt.Font;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.image.BufferedImage;
import java.io.File;
import javax.imageio.ImageIO;

public final class TvBanner {
    public static void main(String[] args) throws Exception {
        BufferedImage banner = new BufferedImage(320, 180, BufferedImage.TYPE_INT_RGB);
        Graphics2D canvas = banner.createGraphics();
        canvas.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BICUBIC);
        canvas.setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING, RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
        canvas.setColor(new Color(0x182641));
        canvas.fillRect(0, 0, 320, 180);
        canvas.drawImage(ImageIO.read(new File(args[0])), 123, 27, 74, 74, null);
        canvas.setColor(Color.WHITE);
        canvas.setFont(new Font(Font.SANS_SERIF, Font.BOLD, 24));
        String title = "SCREEN AXIS";
        canvas.drawString(title, (320 - canvas.getFontMetrics().stringWidth(title)) / 2, 139);
        canvas.dispose();
        ImageIO.write(banner, "png", new File(args[1]));
    }
}
