def median(xs):
    xs.sort()
    n = len(xs)
    return xs[n // 2]
