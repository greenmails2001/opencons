"""Native-loader metadata for the opt-in N9 access-control extension."""

from app.core.module_loader import ModuleManifest

manifest = ModuleManifest(
    name="oe_n9_access_control",
    version="0.1.0",
    display_name="N9 Access Control",
    description="Bounded permission profiles and user groups; disabled pending acceptance",
    author="N9",
    category="integration",
    depends=["oe_users", "oe_projects"],
    auto_install=False,
    enabled=False,
)
