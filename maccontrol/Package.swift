// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "maccontrol",
    platforms: [.macOS(.v14)],
    targets: [.executableTarget(name: "maccontrol", path: "Sources/maccontrol")]
)
