"""不启动容器：拒绝把升级权限静默映成none或放宽沙箱。"""
from kce014_permission_profile import none_profile


def main():
    base = dict(filesystem='none', network=False, database='none')
    for value in (base | dict(network=True), base | dict(filesystem='read'),
                  base | dict(database='read-only'), base | dict(network=0),
                  base | dict(extra='override'), None):
        try:
            none_profile(value)
        except ValueError:
            pass
        else:
            raise AssertionError('unsupported permission escalation accepted')
    actual = none_profile(base)
    assert actual == ['--network', 'none', '--read-only', '--cap-drop', 'ALL',
        '--security-opt', 'no-new-privileges', '--user', '10001:10001']
    assert base == dict(filesystem='none', network=False, database='none')
    print('six privilege/type/extra negatives refused; exact none profile; caller unchanged')


if __name__ == '__main__':
    main()
