"""The JSON API the front end talks to. Every route in here needs someone signed in,
except signing up, signing in, and accepting an invite."""
from . import auth, invoices, members, work_orders

routers = [auth.router, members.router, work_orders.router, invoices.router]
