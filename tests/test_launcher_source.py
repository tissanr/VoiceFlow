import build_app


def test_launcher_ignores_sigpipe_before_socket_io():
    source = build_app.LAUNCHER_C

    assert "#include <signal.h>" in source
    assert "signal(SIGPIPE, SIG_IGN);" in source


def test_launcher_uses_instance_lock_before_socket_server():
    source = build_app.LAUNCHER_C

    assert "acquire_instance_lock" in source
    assert source.index("int lock_fd = acquire_instance_lock();") < source.index(
        "pthread_create(&thread, NULL, socket_server, NULL);"
    )


def test_launcher_socket_replies_do_not_use_raw_send():
    source = build_app.LAUNCHER_C

    assert "static int send_reply(" in source
    assert 'send(cl, "ok", 2, 0)' not in source
    assert 'send(cl, "fail", 4, 0)' not in source
    assert "send(cl, &rms, sizeof(rms), 0)" not in source
