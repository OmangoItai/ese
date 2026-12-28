//! 专项单测只统计当前线程及指定区间内的分配请求。峰值内存由外部进程树计量。
use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;

thread_local! {
    static ACTIVE: Cell<Option<(usize, usize)>> = const { Cell::new(None) };
}

struct Counter;
#[global_allocator]
static ALLOCATOR: Counter = Counter;

fn record(size: usize) {
    ACTIVE.with(|slot| {
        if let Some((count, bytes)) = slot.get() {
            slot.set(Some((count.saturating_add(1), bytes.saturating_add(size))));
        }
    });
}

// 原样转发分配器协议的指针、布局和大小。计数器仅操作无析构器的线程局部整数。
unsafe impl GlobalAlloc for Counter {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        record(layout.size());
        unsafe { System.alloc(layout) }
    }
    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        record(layout.size());
        unsafe { System.alloc_zeroed(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        unsafe { System.dealloc(ptr, layout) }
    }
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, size: usize) -> *mut u8 {
        record(size);
        unsafe { System.realloc(ptr, layout, size) }
    }
}

/// 返回结果、分配请求次数（含重分配）、累计请求字节（按新大小计）。
pub(crate) fn measure<T>(f: impl FnOnce() -> T) -> (T, usize, usize) {
    struct Reset;
    impl Drop for Reset {
        fn drop(&mut self) {
            ACTIVE.with(|slot| slot.set(None));
        }
    }
    ACTIVE.with(|slot| {
        assert!(slot.get().is_none());
        slot.set(Some((0, 0)));
    });
    let _reset = Reset;
    let result = f();
    let (count, bytes) = ACTIVE.with(|slot| slot.get().unwrap());
    (result, count, bytes)
}
