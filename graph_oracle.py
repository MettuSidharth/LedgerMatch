"""Reference implementation for benchmarking, not used in matching."""
from collections import deque
def maximum_matching(edges: dict[int, list[str]], forbidden: tuple[int, str] | None = None) -> dict[int, str]:
    """Bipartite maximum-cardinality matching using iterative augmenting paths."""
    left_to_right: dict[int, str] = {}
    right_to_left: dict[str, int] = {}
    for start in sorted(edges):
        if start in left_to_right:
            continue
        pending = deque([start])
        seen_left = {start}
        parent_right: dict[str, int] = {}
        free = None
        while pending and free is None:
            left = pending.popleft()
            for right in sorted(edges[left]):
                if (left, right) == forbidden or right in parent_right:
                    continue
                parent_right[right] = left
                owner = right_to_left.get(right)
                if owner is None:
                    free = right
                    break
                if owner not in seen_left:
                    seen_left.add(owner)
                    pending.append(owner)
        if free is None:
            continue
        right = free
        while right is not None:
            left = parent_right[right]
            old_right = left_to_right.get(left)
            left_to_right[left] = right
            right_to_left[right] = left
            right = old_right
    return left_to_right


def forced_matching(edges: dict[int, list[str]]) -> dict[int, str]:
    """Return only edges whose removal decreases the maximum matching size."""
    chosen = maximum_matching(edges)
    size = len(chosen)
    return {left: right for left, right in chosen.items()
            if len(maximum_matching(edges, (left, right))) < size}


