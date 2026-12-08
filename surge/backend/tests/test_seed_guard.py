from seed import database_is_local, has_production_flag


def test_only_local_hosts_count_as_local():
    assert database_is_local(None)
    assert database_is_local("localhost")
    assert database_is_local("127.0.0.1")
    assert not database_is_local("ep-cool-name.ap-southeast-1.aws.neon.tech")


def test_production_flag_must_be_exact():
    assert not has_production_flag([])
    assert not has_production_flag(["--yes"])
    assert has_production_flag(["--yes-this-is-production"])
