// swift-tools-version: 6.2
import PackageDescription

/// Mosael iOS 的分层包(ADR 0114 §4):依赖只往下 —— Feature → MosaelUI → MosaelCore → MosaelAPI。
/// Feature 之间不互相引用,由 App 拼起来;MosaelActivities 只是实时活动那几格,App 和 Widget 扩展共用;
/// MosaelPush 是拆通知详情的那一小块(ADR 0121),不依赖别的包,App(经 MosaelCore)和通知扩展共用。
let package = Package(
    name: "MosaelKit",
    defaultLocalization: "zh-Hans",
    platforms: [.iOS(.v26), .macOS(.v26)],
    products: [
        .library(name: "MosaelAPI", targets: ["MosaelAPI"]),
        .library(name: "MosaelActivities", targets: ["MosaelActivities"]),
        .library(name: "MosaelPush", targets: ["MosaelPush"]),
        .library(name: "MosaelCore", targets: ["MosaelCore"]),
        .library(name: "MosaelUI", targets: ["MosaelUI"]),
        .library(name: "ConnectFeature", targets: ["ConnectFeature"]),
        .library(name: "CreateFeature", targets: ["CreateFeature"]),
        .library(name: "ChatFeature", targets: ["ChatFeature"]),
        .library(name: "AssetsFeature", targets: ["AssetsFeature"]),
        .library(name: "MeFeature", targets: ["MeFeature"]),
    ],
    dependencies: [
        .package(url: "https://github.com/apple/swift-openapi-generator", from: "1.10.0"),
        .package(url: "https://github.com/apple/swift-openapi-runtime", from: "1.8.0"),
        .package(url: "https://github.com/apple/swift-openapi-urlsession", from: "1.1.0"),
        .package(url: "https://github.com/apple/swift-http-types", from: "1.3.0"),
        .package(url: "https://github.com/swiftlang/swift-markdown", from: "0.9.0"),
    ],
    targets: [
        .target(
            name: "MosaelAPI",
            dependencies: [.product(name: "OpenAPIRuntime", package: "swift-openapi-runtime")],
            plugins: [.plugin(name: "OpenAPIGenerator", package: "swift-openapi-generator")]
        ),
        .target(name: "MosaelActivities"),
        .target(name: "MosaelPush", resources: [.process("Resources")]),
        .target(
            name: "MosaelCore",
            dependencies: [
                "MosaelAPI",
                "MosaelPush",
                .product(name: "OpenAPIRuntime", package: "swift-openapi-runtime"),
                .product(name: "OpenAPIURLSession", package: "swift-openapi-urlsession"),
                .product(name: "HTTPTypes", package: "swift-http-types"),
            ],
            resources: [.process("Resources")]
        ),
        .target(
            name: "MosaelUI",
            dependencies: ["MosaelActivities", "MosaelCore", .product(name: "Markdown", package: "swift-markdown")],
            resources: [.process("Resources")]
        ),
        .target(name: "ConnectFeature", dependencies: ["MosaelCore", "MosaelUI"], resources: [.process("Resources")]),
        .target(name: "CreateFeature", dependencies: ["MosaelCore", "MosaelUI", "MosaelActivities"], resources: [.process("Resources")]),
        .target(name: "ChatFeature", dependencies: ["MosaelCore", "MosaelUI"], resources: [.process("Resources")]),
        .target(name: "AssetsFeature", dependencies: ["MosaelCore", "MosaelUI"], resources: [.process("Resources")]),
        .target(name: "MeFeature", dependencies: ["MosaelCore", "MosaelUI", "MosaelActivities"], resources: [.process("Resources")]),
        .testTarget(name: "MosaelCoreTests", dependencies: ["MosaelCore"]),
        .testTarget(name: "MosaelUITests", dependencies: ["MosaelUI"]),
        .testTarget(name: "MosaelPushTests", dependencies: ["MosaelPush"]),
    ]
)
