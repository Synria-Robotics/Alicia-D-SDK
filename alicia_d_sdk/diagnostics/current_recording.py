## @file
## @brief 原始A反馈CSV和有界JSON会话记录。
"""15/26与命令行工具共用的原始反馈CSV及JSON记录；显示单位不改变记录值。"""
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from .demo_outputs import default_output_path

## @brief 原始六轴反馈CSV字段顺序；电流始终记录A。
FEEDBACK_CSV_FIELDS = (
    'host_monotonic_s', 'board_timestamp_ms', 'sample_age_ms', 'physical_mode',
    'source', 'profile_id', 'fault', 'transition', 'torque_requested', 'torque_enabled',
    'axis_id', 'position_counts', 'position_deg', 'feedback_valid', 'measurement_valid',
    'measured_A', 'requested_A', 'output_A',
)


def feedback_csv_rows(sample):
    """@brief 逐轴生成原始A反馈记录，位置模式的电流目标字段留空。
    @param sample 包含主机单调时间和原始反馈的采样记录。
    @return 按轴逐条产生原始A反馈记录的迭代器。

    measured_A is the servo's reported current, not calibrated joint torque/external force.
    Raw numbers are retained with validity/age so an invalid sample cannot look like a valid zero.
    """
    f = sample['feedback']
    current_mode = f['physical_mode'] == 1
    flags = f.get('flags', 0)
    for axis, j in enumerate(f['joints'], 1):
        yield dict(
            host_monotonic_s=sample['host_monotonic_s'],
            board_timestamp_ms=f.get('sample_timestamp_ms'), sample_age_ms=f['sample_age_ms'],
            physical_mode='CURRENT' if current_mode else 'POSITION',
            source=f['current_source'] if current_mode else None,
            profile_id=f['profile_id'], fault=f['fault'], transition=f.get('transition'),
            torque_requested=bool(flags & 2), torque_enabled=bool(flags & 4),
            axis_id=axis, position_counts=j['position'],
            position_deg=(2048-j['position'])*360/4096 if f['profile_id'] in (2, 3) else None,
            feedback_valid=j['valid'],
            measurement_valid=j['valid'] and f['sample_age_ms'] <= 20 and not f['fault'],
            measured_A=j['measured_ampere'],
            requested_A=j['requested_ampere'] if current_mode else None,
            output_A=j['output_ampere'] if current_mode else None,
        )


class SessionRecorder:
    """@brief 原始A反馈CSV和有界JSON会话记录器，文件采用独占创建。
    """

    def __init__(self, config):
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        self.output = (Path(config.output) if config.output is not None else
                       default_output_path(config.mode, f'demo-{config.mode}-gui-{stamp}.json'))
        self.csv_path = Path(config.csv_path or self.output.with_suffix('.csv'))
        if self.output.resolve() == self.csv_path.resolve():
            raise ValueError('CSV与JSON路径不能相同')
        self.stream = self.output.open('x+', encoding='utf-8')
        try:
            self.table = self.csv_path.open('x', encoding='utf-8-sig', newline='')
        except Exception:
            self.stream.close()
            raise
        self.writer = csv.DictWriter(self.table, fieldnames=FEEDBACK_CSV_FIELDS)
        self.writer.writeheader()
        self.report = dict(started_utc=datetime.now(timezone.utc).isoformat(), mode=config.mode,
                           port=config.port, observe=config.observe, peaks_A=config.peaks,
                           estimated_torque_gains_nm_per_A=config.torque_gains,
                           torque_is_calibrated=False, recorded_samples=0, events=[])
        self.last_flush = 0.

    def record(self, kind, payload):
        """@brief 增量写入反馈与有限数量的会话事件。
        @param kind 事件或采集会话类别。
        @param payload 协议载荷字节序列。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        if kind == 'mount':
            self.report['mount_configuration'] = payload
        if kind == 'connection':
            self.report['port'] = payload['port']
        if kind == 'feedback':
            if payload['feedback'] is not None:
                self.writer.writerows(feedback_csv_rows(payload))
                self.report['recorded_samples'] += 1
            self.report['last_sample'] = payload
        else:
            self.report['events'].append(dict(utc=datetime.now(timezone.utc).isoformat(), kind=kind, detail=payload))
            self.report['events'] = self.report['events'][-100:]
        if kind != 'feedback' or time.monotonic() - self.last_flush >= 1.:
            self.flush()

    def flush(self):
        """@brief 刷新CSV并重写有界JSON摘要，保留原始测量单位A。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        self.table.flush()
        self.stream.seek(0)
        json.dump(self.report, self.stream, ensure_ascii=False, indent=2, allow_nan=False)
        self.stream.truncate()
        self.stream.flush()
        self.last_flush = time.monotonic()

    def close(self):
        """@brief 刷新并关闭当前会话的记录文件。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        self.report['finished_utc'] = datetime.now(timezone.utc).isoformat()
        try:
            self.flush()
        finally:
            self.table.close()
            self.stream.close()
