from pprint import pprint

class Test:
    def __init__(self, user_id=""):
        print("locals inside init ...", locals())

x = locals()
# name="budi"
# print(x)
pprint(x)
print("\n\n")


t = Test()
