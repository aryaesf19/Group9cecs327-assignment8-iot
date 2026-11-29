"""Self-balancing binary search tree (AVL tree) of readings keyed by timestamp.

The query service fetches each data source once per query and stores every
reading in this tree. Each time window (past hour, week, month, 24 hours) is
then answered with a range search instead of another database round trip.

Why an AVL tree instead of a plain binary search tree: readings come back from
PostgreSQL already sorted by time. Inserting sorted keys into a plain binary
search tree builds a chain (effectively a linked list) with O(n) searches. The
AVL tree rotates after inserts so its height stays O(log n).

Complexity:
- insert: O(log n)
- range search: O(log n + k) for k matching readings
"""


class _Node:
    __slots__ = ("key", "items", "left", "right", "height")

    def __init__(self, key, item):
        self.key = key
        # Several readings can share one timestamp (one MQTT message carries
        # several sensors), so each node keeps a list of readings.
        self.items = [item]
        self.left = None
        self.right = None
        self.height = 1


def _height(node):
    return node.height if node else 0


def _update_height(node):
    node.height = 1 + max(_height(node.left), _height(node.right))


def _balance_factor(node):
    return _height(node.left) - _height(node.right)


def _rotate_right(node):
    pivot = node.left
    node.left = pivot.right
    pivot.right = node
    _update_height(node)
    _update_height(pivot)
    return pivot


def _rotate_left(node):
    pivot = node.right
    node.right = pivot.left
    pivot.left = node
    _update_height(node)
    _update_height(pivot)
    return pivot


def _rebalance(node):
    _update_height(node)
    balance = _balance_factor(node)

    if balance > 1:
        if _balance_factor(node.left) < 0:
            node.left = _rotate_left(node.left)
        return _rotate_right(node)

    if balance < -1:
        if _balance_factor(node.right) > 0:
            node.right = _rotate_right(node.right)
        return _rotate_left(node)

    return node


class ReadingTree:
    """AVL tree mapping timestamps to the readings taken at that time."""

    def __init__(self, items=(), key=lambda item: item.timestamp):
        self._root = None
        self._size = 0
        self._key = key

        for item in items:
            self.insert(item)

    def __len__(self):
        return self._size

    @property
    def height(self):
        return _height(self._root)

    def insert(self, item):
        self._root = self._insert(self._root, self._key(item), item)
        self._size += 1

    def _insert(self, node, key, item):
        if node is None:
            return _Node(key, item)

        if key < node.key:
            node.left = self._insert(node.left, key, item)
        elif key > node.key:
            node.right = self._insert(node.right, key, item)
        else:
            node.items.append(item)
            return node

        return _rebalance(node)

    def range(self, start, end):
        """Return readings with start <= key < end, in time order.

        Uses an explicit stack (in-order traversal) and skips subtrees that
        lie entirely outside the range.
        """
        results = []
        stack = []
        node = self._root

        while stack or node:
            while node:
                stack.append(node)
                # Keys in the left subtree are smaller; skip it if this node
                # is already before the start of the range.
                node = node.left if node.key >= start else None

            node = stack.pop()

            if start <= node.key < end:
                results.extend(node.items)

            # Keys in the right subtree are larger; skip it once this node is
            # at or past the end of the range.
            node = node.right if node.key < end else None

        return results

    def __iter__(self):
        stack = []
        node = self._root

        while stack or node:
            while node:
                stack.append(node)
                node = node.left

            node = stack.pop()
            yield from node.items
            node = node.right
