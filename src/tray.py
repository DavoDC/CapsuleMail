"""Tray icon: Open (default) and Quit. Without pystray the app runs with no icon."""

import threading
import webbrowser

import tray_identity


def icon_image(size=64):
    """The favicon's envelope, authored on a 16px grid."""
    from PIL import Image, ImageDraw
    unit = 16
    image = Image.new("RGBA", (16 * unit, 16 * unit), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 255, 255), radius=3 * unit, fill="#f2b36b")
    draw.rectangle((3 * unit, 4 * unit, 13 * unit, 12 * unit), fill="#1b1510")
    draw.line((3 * unit, 4 * unit, 8 * unit, 8 * unit, 13 * unit, 4 * unit), fill="#f2b36b", width=unit)
    return image.resize((size, size), Image.LANCZOS)


def start(url, on_quit, log):
    """Show the icon on a thread. Returns a function that removes it."""
    try:
        import pystray
        image = icon_image()
    except ImportError:
        log("no tray icon: pip install pystray pillow")
        return lambda: None

    def quit_app(icon, item):
        icon.stop()
        on_quit()

    menu = pystray.Menu(
        pystray.MenuItem("Open CapsuleMail", lambda icon, item: webbrowser.open(url), default=True),
        pystray.MenuItem("Quit dashboard", quit_app),
    )
    icon = pystray.Icon("CapsuleMail", image, "CapsuleMail", menu)
    tray_identity.apply_guid(icon, tray_identity.TRAY_GUID, log=log)
    threading.Thread(target=icon.run, daemon=True).start()
    return icon.stop
