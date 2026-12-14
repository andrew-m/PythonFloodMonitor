from machine import Pin, SPI
import framebuf
import utime

EPD_WIDTH = 400
EPD_HEIGHT = 300

SCK_PIN = 10
DIN_PIN = 11
RST_PIN = 12
DC_PIN = 8
CS_PIN = 9
BUSY_PIN = 13

# A full 3-colour refresh takes ~15-20s. If BUSY is still asserted well after
# that, the controller is wedged: raise rather than wait forever.
BUSY_TIMEOUT_MS = 60000


class EPD_4in2_B:
    def __init__(self):
        self.reset_pin = Pin(RST_PIN, Pin.OUT)
        self.busy_pin = Pin(BUSY_PIN, Pin.IN, Pin.PULL_UP)
        self.cs_pin = Pin(CS_PIN, Pin.OUT)
        self.sck_pin = 1
        self.din_pin = 1
        self.width = EPD_WIDTH
        self.height = EPD_HEIGHT
        self.flag = 0

        self.spi = SPI(1, baudrate=4_000_000, sck=Pin(SCK_PIN), mosi=Pin(DIN_PIN))
        self.dc_pin = Pin(DC_PIN, Pin.OUT)

        self.buffer_black = bytearray(self.height * self.width // 8)
        self.buffer_red = bytearray(self.height * self.width // 8)
        self.imageblack = framebuf.FrameBuffer(self.buffer_black, self.width, self.height, framebuf.MONO_HLSB)
        self.imagered = framebuf.FrameBuffer(self.buffer_red, self.width, self.height, framebuf.MONO_HLSB)

        self.EPD_4IN2B_Init()
        self.EPD_4IN2B_Clear()
        utime.sleep_ms(500)

    def digital_write(self, pin, value):
        pin.value(value)

    def digital_read(self, pin):
        return pin.value()

    def delay_ms(self, delaytime):
        utime.sleep(delaytime / 1000.0)

    def spi_writebyte(self, data):
        self.spi.write(bytearray(data))

    def gpio_init(self):
        self.spi.deinit()

    def spi_init(self):
        self.spi = SPI(1, baudrate=4_000_000, sck=Pin(SCK_PIN), mosi=Pin(DIN_PIN))
        self.dc_pin = Pin(DC_PIN, Pin.OUT)

    def reset(self):
        self.digital_write(self.reset_pin, 1)
        self.delay_ms(200)
        self.digital_write(self.reset_pin, 0)
        self.delay_ms(2)
        self.digital_write(self.reset_pin, 1)
        self.delay_ms(200)

    def send_command(self, command):
        self.digital_write(self.dc_pin, 0)
        self.digital_write(self.cs_pin, 0)
        self.spi_writebyte([command])
        self.digital_write(self.cs_pin, 1)

    def send_data(self, data):
        self.digital_write(self.dc_pin, 1)
        self.digital_write(self.cs_pin, 0)
        self.spi_writebyte([data])
        self.digital_write(self.cs_pin, 1)

    def send_data1(self, buf):
        # buf must be a bytes-like object; written directly to avoid copying.
        self.digital_write(self.dc_pin, 1)
        self.digital_write(self.cs_pin, 0)
        self.spi.write(buf)
        self.digital_write(self.cs_pin, 1)

    def _row_bytes(self):
        return self.width // 8 if (self.width % 8 == 0) else (self.width // 8 + 1)

    def _send_fill(self, value):
        # Send one plane of a constant value, a row at a time (no large temporary buffers).
        row = bytes([value]) * self._row_bytes()
        for _ in range(self.height):
            self.send_data1(row)

    def _send_inverted(self, image):
        # Send a plane with every byte inverted, a row at a time, without modifying image.
        wide = self._row_bytes()
        row = bytearray(wide)
        for j in range(self.height):
            base = j * wide
            for i in range(wide):
                row[i] = ~image[base + i] & 0xFF
            self.send_data1(row)

    def send_read(self):
        j = 0x00
        self.sck_pin = Pin(SCK_PIN, Pin.OUT)
        self.din_pin = Pin(DIN_PIN, Pin.IN, Pin.PULL_UP)
        self.digital_write(self.dc_pin, 1)
        self.digital_write(self.cs_pin, 0)
        for _ in range(0, 8):
            self.digital_write(self.sck_pin, 0)
            j = j << 1
            if self.digital_read(self.din_pin) == 1:
                j = j | 0x01
            else:
                j = j & 0xFE
            self.digital_write(self.sck_pin, 1)
        self.digital_write(self.cs_pin, 1)
        return j

    def ReadBusy(self):
        busy_level = 1 if self.flag == 1 else 0
        start = utime.ticks_ms()
        while self.digital_read(self.busy_pin) == busy_level:
            if utime.ticks_diff(utime.ticks_ms(), start) > BUSY_TIMEOUT_MS:
                raise RuntimeError("Display busy timeout")
            self.delay_ms(100)

    def TurnOnDisplay(self):
        if self.flag == 1:
            self.send_command(0x22)
            self.send_data(0xF7)
            self.send_command(0x20)
            self.ReadBusy()
        else:
            self.send_command(0x12)
            self.delay_ms(100)
            self.ReadBusy()

    def EPD_4IN2B_Init(self):
        self.reset()
        self.send_command(0x2F)

        self.delay_ms(100)
        self.gpio_init()
        i = self.send_read()
        self.spi_init()

        if i == 0x01:
            self.flag = 1
            self.ReadBusy()
            self.send_command(0x12)
            self.ReadBusy()

            self.send_command(0x3C)
            self.send_data(0x05)

            self.send_command(0x18)
            self.send_data(0x80)

            self.send_command(0x11)
            self.send_data(0x03)

            self.send_command(0x44)
            self.send_data(0x00)
            self.send_data(self.width // 8 - 1)

            self.send_command(0x45)
            self.send_data(0x00)
            self.send_data(0x00)
            self.send_data((self.height - 1) % 256)
            self.send_data((self.height - 1) // 256)

            self.send_command(0x4E)
            self.send_data(0x00)
            self.send_command(0x4F)
            self.send_data(0x00)
            self.send_data(0x00)
            self.ReadBusy()
        else:
            self.flag = 0
            self.send_command(0x04)
            self.ReadBusy()

            self.send_command(0x00)
            self.send_data(0x0F)

    def EPD_4IN2B_Clear(self):
        if self.flag == 1:
            self.send_command(0x24)
            self._send_fill(0xFF)

            self.send_command(0x26)
            self._send_fill(0x00)
        else:
            self.send_command(0x10)
            self._send_fill(0xFF)

            self.send_command(0x13)
            self._send_fill(0x00)

        self.TurnOnDisplay()

    def EPD_4IN2B_Display(self, blackImage, redImage):
        if self.flag == 1:
            self.send_command(0x24)
            self.send_data1(blackImage)

            self.send_command(0x26)
            self._send_inverted(redImage)
        else:
            self.send_command(0x10)
            self.send_data1(blackImage)

            self.send_command(0x13)
            self._send_inverted(redImage)

        self.TurnOnDisplay()

    def Sleep(self):
        if self.flag == 1:
            self.send_command(0x10)
            self.send_data(0x03)
        else:
            self.send_command(0x50)
            self.send_data(0xF7)
            self.send_command(0x02)
            self.ReadBusy()
            self.send_command(0x07)
            self.send_data(0xA5)
