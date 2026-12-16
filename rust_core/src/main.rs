//! PRM Rust Core sidecar（Beta 6.9.1）
//!
//! 每秒向 stdout 输出一行 JSON（JSON Lines）：每逻辑 CPU 使用率、总负载和系统内存快照。
//! - 6.9.1：适配 sysinfo 0.30（0.30 起去掉了 CpuExt / SystemExt trait，6.9.0 因此无法编译）。
//! - 6.9.1：主程序退出或崩溃时 stdin 被关闭，sidecar 随即退出，不会残留进程，
//!   也不会占住 PyInstaller 的临时解压目录。
//! - 6.9.1：输出 protocol 字段，Python 端按协议号而不是程序版本号校验，升级版本号不再导致数据被丢弃。
use serde::Serialize;
use std::{
    io::{self, Read, Write},
    process,
    thread,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use sysinfo::System;

const ENGINE: &str = "PRM Rust Core";
const PROTOCOL: u32 = 1;

#[derive(Serialize)]
struct Snapshot {
    engine: &'static str,
    protocol: u32,
    version: &'static str,
    timestamp_ms: u128,
    cpu_per_core: Vec<f32>,
    cpu_load: f32,
    mem_total: u64,
    mem_used: u64,
    mem_available: u64,
    mem_percent: f32,
}

/// 把单个读数限制在 0..=100，NaN / 无穷大按 0 处理（JSON 不能表示 NaN，序列化会出错）。
fn clamp_pct(v: f32) -> f32 {
    if v.is_finite() { v.clamp(0.0, 100.0) } else { 0.0 }
}

fn average(values: &[f32]) -> f32 {
    if values.is_empty() {
        0.0
    } else {
        clamp_pct(values.iter().sum::<f32>() / values.len() as f32)
    }
}

fn mem_percent(used: u64, total: u64) -> f32 {
    if total == 0 { 0.0 } else { clamp_pct((used as f64 * 100.0 / total as f64) as f32) }
}

fn build_snapshot(per_core_raw: Vec<f32>, total: u64, used: u64, available: u64, now_ms: u128) -> Snapshot {
    let per_core: Vec<f32> = per_core_raw.into_iter().map(clamp_pct).collect();
    let used = used.min(total);
    Snapshot {
        engine: ENGINE,
        protocol: PROTOCOL,
        version: env!("CARGO_PKG_VERSION"),
        timestamp_ms: now_ms,
        cpu_load: average(&per_core),
        cpu_per_core: per_core,
        mem_total: total,
        mem_used: used,
        mem_available: available.min(total),
        mem_percent: mem_percent(used, total),
    }
}

/// 主程序通过管道持有 stdin；读到 EOF（主程序退出 / 崩溃）就结束本进程。
fn watch_parent() {
    thread::spawn(|| {
        let mut buf = [0u8; 64];
        let mut stdin = io::stdin();
        loop {
            match stdin.read(&mut buf) {
                Ok(0) | Err(_) => process::exit(0),
                Ok(_) => {}
            }
        }
    });
}

fn main() {
    if std::env::args().any(|a| a == "--version") {
        println!("{ENGINE} {} protocol {PROTOCOL}", env!("CARGO_PKG_VERSION"));
        return;
    }
    if !std::env::args().any(|a| a == "--no-parent-watch") {
        watch_parent();
    }

    let mut system = System::new();
    // 第一次采样只建立基线（sysinfo 的 CPU 使用率需要两次刷新之间的差值）。
    system.refresh_cpu();
    system.refresh_memory();
    thread::sleep(Duration::from_millis(500).max(sysinfo::MINIMUM_CPU_UPDATE_INTERVAL));

    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    loop {
        system.refresh_cpu();
        system.refresh_memory();
        let per_core: Vec<f32> = system.cpus().iter().map(|c| c.cpu_usage()).collect();
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_millis();
        let snap = build_snapshot(
            per_core,
            system.total_memory(),
            system.used_memory(),
            system.available_memory(),
            now,
        );
        if serde_json::to_writer(&mut out, &snap).is_err() {
            break;
        }
        if out.write_all(b"\n").is_err() || out.flush().is_err() {
            break; // 管道已关闭：主程序不在了
        }
        thread::sleep(Duration::from_secs(1));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clamp_handles_nan_and_range() {
        assert_eq!(clamp_pct(f32::NAN), 0.0);
        assert_eq!(clamp_pct(f32::INFINITY), 0.0);
        assert_eq!(clamp_pct(-3.0), 0.0);
        assert_eq!(clamp_pct(130.0), 100.0);
        assert_eq!(clamp_pct(42.5), 42.5);
    }

    #[test]
    fn average_of_cores() {
        assert_eq!(average(&[]), 0.0);
        assert!((average(&[10.0, 20.0, 30.0]) - 20.0).abs() < 1e-4);
    }

    #[test]
    fn memory_percent() {
        assert_eq!(mem_percent(1, 0), 0.0);
        assert!((mem_percent(8 << 30, 16 << 30) - 50.0).abs() < 1e-4);
    }

    #[test]
    fn snapshot_serializes_expected_fields() {
        let s = build_snapshot(vec![10.0, f32::NAN, 150.0], 100, 120, 200, 1234);
        let v: serde_json::Value = serde_json::from_str(&serde_json::to_string(&s).unwrap()).unwrap();
        assert_eq!(v["engine"], ENGINE);
        assert_eq!(v["protocol"], PROTOCOL);
        assert_eq!(v["version"], env!("CARGO_PKG_VERSION"));
        assert_eq!(v["cpu_per_core"].as_array().unwrap().len(), 3);
        assert_eq!(v["cpu_per_core"][1], 0.0);
        assert_eq!(v["cpu_per_core"][2], 100.0);
        assert_eq!(v["mem_used"], 100); // 不超过总量
        assert_eq!(v["mem_available"], 100);
        assert_eq!(v["mem_percent"], 100.0);
        assert_eq!(v["timestamp_ms"], 1234);
    }
}
