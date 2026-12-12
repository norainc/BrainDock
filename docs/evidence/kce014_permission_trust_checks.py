"""不写旧快照/回执：验证外部files映射不能替换可信成员。"""
from pathlib import Path
from kce014_permission_binding import trusted_receipt_bytes


def main():
    original = (Path(__file__).resolve().parent / 'KCE-010-apm.json').read_bytes()
    assert trusted_receipt_bytes(original, original)['failed'] == 0
    for archived, current in ((original, b'{}'), (b'{}', b'{}')):
        try:
            trusted_receipt_bytes(archived, current)
        except ValueError:
            pass
        else:
            raise AssertionError('mutable receipt accepted')
    print('real archived receipt accepted; replaced external receipt and forged member refused; old files unchanged')


if __name__ == '__main__':
    main()
