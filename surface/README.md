# Surface PC software

The existing PS4/pygame controller script belongs here (`surface/legacy/`), unchanged.
It was not found on the development PC when this project was set up. Once it is
added, a matching UDP decoder will be written on the Pi side (see docs/PROTOCOL.md).

Until then, `tools/udp_test_sender.py --pygame` can stand in for testing.
