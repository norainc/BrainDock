"""负测扫描报告路径去标识与底层异常不透出；无文件扫描。"""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from unittest.mock import patch
import kce014_secret_shape_run as driver


def main():
    secret_path = 'knowledge/wiki/SYNTHETIC_PRIVATE_PATH.md'
    value = driver.input_hashes({secret_path: {'sha256': 'a' * 64}})
    assert len(value) == 1 and all(len(k) == 64 for k in value)
    assert secret_path not in json.dumps(value) and list(value.values()) == ['a' * 64]
    for behavior in (False, OSError('SYNTHETIC_PRIVATE_ERROR_PATH')):
        output, errors = StringIO(), StringIO()
        options = {'side_effect': behavior} if isinstance(behavior, Exception) else {'return_value': behavior}
        with patch.object(driver, 'main', **options), redirect_stderr(errors), redirect_stdout(output):
            result = driver.entrypoint()
        assert result == 1 and not output.getvalue()
        assert errors.getvalue() == 'scan failed; sanitized report may be unavailable\n'
        assert 'SYNTHETIC_PRIVATE' not in errors.getvalue() and 'Traceback' not in errors.getvalue()
    print('raw input paths hashed; false and lower OSError produce fixed nonzero sanitized output')


if __name__ == '__main__':
    main()
