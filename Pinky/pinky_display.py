from waveshare_epd_4in2b import EPD_4in2_B


class PinkyDisplay:
    """Owns the e-ink panel and its two framebuffers.

    Create this once at startup and reuse it: the buffers are allocated once and
    never reallocated. The panel is put into deep sleep after every refresh (as
    Waveshare recommend) and woken with a full reset + init before the next one,
    so each refresh starts from a known controller state.
    """

    def __init__(self):
        self._epd = EPD_4in2_B()  # allocates buffers, initialises and clears the panel
        self._epd.Sleep()

    def frame_size(self, use_3color: bool) -> int:
        size = len(self._epd.buffer_black)
        if use_3color:
            size += len(self._epd.buffer_red)
        return size

    def clear(self):
        self._epd.imageblack.fill(0xFF)
        self._epd.imagered.fill(0x00)

    def text_black(self, text, x, y):
        self._epd.imageblack.text(text, x, y, 0x00)

    def text_red(self, text, x, y):
        self._epd.imagered.text(text, x, y, 0xFF)

    def set_black_framebuffer_bytes(self, buf):
        if len(buf) != len(self._epd.buffer_black):
            raise ValueError("Unexpected framebuffer size")
        self._epd.buffer_black[:] = buf
        self._epd.imagered.fill(0x00)

    def set_3color_framebuffer_bytes(self, buf):
        """Set both black and red framebuffer planes from a single buffer.

        Buffer format: first 15000 bytes = black plane, next 15000 bytes = red plane.
        Total expected size: 30000 bytes for 400x300 display.
        """
        expected_size = self.frame_size(True)
        if len(buf) != expected_size:
            raise ValueError("Expected {} bytes for 3-color framebuffer, got {}".format(expected_size, len(buf)))

        black_size = len(self._epd.buffer_black)
        mv = memoryview(buf)  # slicing a memoryview avoids copying the data
        self._epd.buffer_black[:] = mv[:black_size]
        self._epd.buffer_red[:] = mv[black_size:]

    def show(self):
        epd = self._epd
        epd.EPD_4IN2B_Init()  # hardware reset wakes the panel from deep sleep
        epd.EPD_4IN2B_Display(epd.buffer_black, epd.buffer_red)
        epd.Sleep()

    def sleep(self):
        self._epd.Sleep()
