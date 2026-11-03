from bpi_vif_manager.models import ApInfo, RadioInfo, VifConfig, VifStatus


class TestRadioInfo:
    def test_create_radio_info(self):
        radio = RadioInfo(
            name="phy0",
            band="2g",
            channel=1,
            htmode="HE20",
            device_path="platform/soc/18000000.wifi",
        )
        assert radio.name == "phy0"
        assert radio.band == "2g"
        assert radio.channel == 1

    def test_radio_display_name(self):
        radio = RadioInfo(name="phy0", band="2g", channel=1, htmode="HE20", device_path="p")
        assert radio.display_name == "phy0 (2.4G ch1)"

        radio5 = RadioInfo(name="phy1", band="5g", channel=36, htmode="HE80", device_path="p")
        assert radio5.display_name == "phy1 (5G ch36)"


class TestApInfo:
    def test_create_ap_info(self):
        ap = ApInfo(
            ssid="TestNetwork",
            bssid="AA:BB:CC:DD:EE:FF",
            channel=6,
            signal=-45,
            encryption="WPA3-SAE",
            frequency=2437,
        )
        assert ap.ssid == "TestNetwork"
        assert ap.bssid == "AA:BB:CC:DD:EE:FF"
        assert ap.signal == -45


class TestVifConfig:
    def test_create_vif_config(self):
        cfg = VifConfig(
            index=0,
            radio_name="radio0",
            ssid="Home",
            bssid="AA:BB:CC:DD:EE:FF",
            encryption="sae-mixed",
            key="password123",
            macaddr="02:AB:CD:EF:01:02",
        )
        assert cfg.index == 0
        assert cfg.section_name == "vif_0"
        assert cfg.network_name == "vif0_net"
        assert cfg.firewall_zone_name == "vif0_zone"


class TestVifStatus:
    def test_create_vif_status(self):
        status = VifStatus(
            index=0,
            radio_name="radio0",
            ssid="Home",
            bssid="AA:BB:CC:DD:EE:FF",
            ip_address="192.168.1.100",
            state="associated",
            macaddr="02:AB:CD:EF:01:02",
        )
        assert status.state == "associated"
        assert status.is_connected

    def test_disconnected_status(self):
        status = VifStatus(
            index=0,
            radio_name="radio0",
            ssid="",
            bssid="",
            ip_address="",
            state="disconnected",
            macaddr="",
        )
        assert not status.is_connected
