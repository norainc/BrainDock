"""仅内存中的无效合成canary；不写密钥文件、不联网。"""
from kce014_secret_shape_scan import scan


def main():
    canaries = {
        'private_key_header': b'-----BEGIN PRIVATE KEY-----\nSYNTHETIC_NOT_A_KEY',
        'aws_access_id': ('AKIA' + 'A' * 16).encode(),
        'aws_session_id': ('ASIA' + 'B' * 16).encode(),
        'github_classic': ('ghp_' + 'c' * 36).encode(),
        'github_fine_grained': ('github_pat_' + 'd' * 22 + '_' + 'e' * 59).encode(),
        'sk_key_shape': ('sk-proj-' + 'f' * 48).encode(),
        'bearer_value': ('Authorization: Bearer ' + 'g' * 32).encode(),
        'password_assignment': b'password = "synthetic-canary-value"',
        'credential_url': b'postgresql://canary:synthetic-value@localhost/db',
    }
    for name, raw in canaries.items():
        results = scan(raw)
        assert results, 'canary missed: ' + name
        assert ('aws_access_id' if name == 'aws_session_id' else name) in {item['rule'] for item in results}
        assert all(set(item) == {'rule', 'count'} and type(item['count']) is int and item['count'] > 0 for item in results)
        assert raw.decode() not in str(results), 'raw canary leaked'
    assert scan('普通合成知识。No passwords or actual credentials.\n'.encode()) == []
    for raw in (b'\xff', b'x' * (8 * 1024 * 1024 + 1)):
        try:
            scan(raw)
        except ValueError:
            pass
        else:
            raise AssertionError('invalid/budget input accepted')
    print('9 canaries detected; benign empty; invalid UTF8 and budget rejected; output has only rule/count')


if __name__ == '__main__':
    main()
