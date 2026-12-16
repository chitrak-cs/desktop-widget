"""macOS-style desktop widgets for GNOME on X11."""
import gi

# Pin versions before anything imports gi.repository (GTK 4 is also installed).
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
gi.require_version("Wnck", "3.0")
