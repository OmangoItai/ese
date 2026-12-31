/// 一组 id 的排列是不是原数组的一个排列（不少、不多、不重复）。
pub(crate) fn is_permutation<T: Ord + Copy>(got: &[T], original: &[T]) -> bool {
    if got.len() != original.len() {
        return false;
    }
    let mut a = got.to_vec();
    let mut b = original.to_vec();
    a.sort_unstable();
    b.sort_unstable();
    a == b
}
