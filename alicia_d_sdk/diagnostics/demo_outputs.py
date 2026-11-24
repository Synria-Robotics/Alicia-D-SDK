## @file
## @brief demo自动生成记录的集中输出路径，不负责业务流程或串口。
"""源码运行默认写到仓库outputs；安装包独立使用时写到当前目录outputs。"""
from pathlib import Path


def default_output_path(category, filename):
    """@brief 为自动生成的记录准备分类目录，显式用户路径不经过本函数。
    @param category 记录类别，例如current、gravity、mount。
    @param filename 当前会话自动生成的文件名。
    @return 集中输出目录中的文件路径，文件仍由调用方独占创建。
    """
    source_root = Path(__file__).resolve().parents[2]
    root = source_root if (source_root / 'pyproject.toml').is_file() else Path.cwd()
    output = root / 'outputs' / category
    output.mkdir(parents=True, exist_ok=True)
    return output / filename
