def price(n):
    if type(n) is not int or n < 0:
        raise ValueError('invalid quantity')
    return n * 100
