"""仅验收none策略映射；拒绝其他权限，不是产品执行入口。"""


def none_profile(permissions):
    if (not isinstance(permissions, dict) or set(permissions) != {'filesystem', 'network', 'database'}
            or permissions['filesystem'] != 'none' or permissions['database'] != 'none'
            or type(permissions['network']) is not bool or permissions['network'] is not False):
        raise ValueError('only explicit none permissions are supported by this test')
    return ['--network', 'none', '--read-only', '--cap-drop', 'ALL',
        '--security-opt', 'no-new-privileges', '--user', '10001:10001']
