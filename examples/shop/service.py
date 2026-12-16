import pricing
import helper


def total(n):
    return pricing.price(n)


def save(n):
    return helper.save(total(n))
