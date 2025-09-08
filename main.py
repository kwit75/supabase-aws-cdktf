#!/usr/bin/env python3

from constructs import Construct
from cdktf import App, TerraformStack

from infrastructure.supabase_stack import SupabaseStack


def main():
    app = App()
    SupabaseStack(app, "supabase-aws")
    app.synth()


if __name__ == "__main__":
    main()