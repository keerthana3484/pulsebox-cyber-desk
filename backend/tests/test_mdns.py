from mdns import MDNSAdvertiser

def test_mdns_advertiser_initialization():
    advertiser = MDNSAdvertiser(name="pulsebox-test", port=5000)
    assert advertiser.name == "pulsebox-test"
    assert advertiser.port == 5000
    assert not advertiser._is_running

def test_mdns_advertiser_lifecycle():
    advertiser = MDNSAdvertiser(name="pulsebox-test-unit", port=5999)
    # Start (should handle network/multicast gracefully in tests)
    started = advertiser.start()
    assert isinstance(started, bool)

    # Stop
    advertiser.stop()
    assert not advertiser._is_running
