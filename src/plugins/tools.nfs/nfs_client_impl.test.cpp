#include "nfs_client_impl.h"

#include <fstream>
#include <string>
#include <vector>
#if !defined(_WIN32)
#include <unistd.h>
#endif

#include <gtest/gtest.h>

#include <dsn/cpp/test_utils.h>

namespace dsn {
namespace service {
namespace {

std::string create_export_source(const std::string &name)
{
    const auto path = utils::filesystem::path_combine("data", name);
    EXPECT_TRUE(utils::filesystem::remove_path(path));
    EXPECT_TRUE(utils::filesystem::create_directory(path));
    std::string absolute;
    EXPECT_TRUE(utils::filesystem::get_absolute_path(path, absolute));
    return absolute;
}

error_code copy_remote_files(const rpc_address &remote,
                             const std::string &source_dir,
                             const std::vector<std::string> &files,
                             const std::string &destination_dir,
                             bool overwrite)
{
    error_code result = ERR_INVALID_STATE;
    auto task = file::copy_remote_files(remote,
                                        source_dir,
                                        files,
                                        destination_dir,
                                        overwrite,
                                        LPC_AIO_TEST_NFS,
                                        nullptr,
                                        [&result](error_code err, size_t) { result = err; });
    if (task == nullptr) {
        return ERR_INVALID_STATE;
    }
    if (!task->wait(20000)) {
        task->cancel(true);
        return ERR_TIMEOUT;
    }
    return result;
}

error_code copy_remote_directory(const rpc_address &remote,
                                 const std::string &source_dir,
                                 const std::string &destination_dir)
{
    error_code result = ERR_INVALID_STATE;
    auto task = file::copy_remote_directory(remote,
                                            source_dir,
                                            destination_dir,
                                            false,
                                            LPC_AIO_TEST_NFS,
                                            nullptr,
                                            [&result](error_code err, size_t) { result = err; });
    if (task == nullptr) {
        return ERR_INVALID_STATE;
    }
    if (!task->wait(20000)) {
        task->cancel(true);
        return ERR_TIMEOUT;
    }
    return result;
}

void write_file(const std::string &path, const std::string &contents)
{
    std::ofstream stream(path, std::ios::binary | std::ios::trunc);
    ASSERT_TRUE(stream.is_open());
    stream.write(contents.data(), contents.size());
    ASSERT_TRUE(stream.good());
}

std::string read_file(const std::string &path)
{
    std::ifstream stream(path, std::ios::binary);
    EXPECT_TRUE(stream.is_open());
    return std::string((std::istreambuf_iterator<char>(stream)),
                       std::istreambuf_iterator<char>());
}

TEST(tools_nfs, copy_helpers_validate_configuration_and_write_results)
{
    using namespace nfs_client_detail;

    EXPECT_EQ(default_copy_block_bytes, normalize_copy_block_bytes(0));
    EXPECT_EQ(default_copy_block_bytes,
              normalize_copy_block_bytes(
                  static_cast<uint64_t>((std::numeric_limits<int32_t>::max)()) + 1));
    EXPECT_EQ(static_cast<uint32_t>((std::numeric_limits<int32_t>::max)()),
              normalize_copy_block_bytes((std::numeric_limits<int32_t>::max)()));
    EXPECT_EQ(4096u, normalize_copy_block_bytes(4096));

    const int preserve_flags = destination_open_flags(false);
    EXPECT_NE(0, preserve_flags & O_EXCL);
    EXPECT_EQ(0, preserve_flags & O_TRUNC);

    const int overwrite_flags = destination_open_flags(true);
    EXPECT_NE(0, overwrite_flags & O_TRUNC);
    EXPECT_EQ(0, overwrite_flags & O_EXCL);

    EXPECT_EQ(ERR_OK, local_write_result(ERR_OK, 64, 64));
    EXPECT_EQ(ERR_FILE_OPERATION_FAILED, local_write_result(ERR_OK, 63, 64));
    EXPECT_EQ(ERR_TIMEOUT, local_write_result(ERR_TIMEOUT, 63, 64));
}

TEST(tools_nfs, empty_directory_copy_completes)
{
    ASSERT_TRUE(utils::test::prepare_test_tmp_dir("dsn.tools.nfs.empty_directory"));
    const auto source = create_export_source("nfs_empty");
    const std::string destination =
        utils::test::test_tmp_path("dsn.tools.nfs.empty_directory", "destination");

    EXPECT_EQ(ERR_OK,
              copy_remote_directory(rpc_address("127.0.0.1", 20101), source, destination));
}

TEST(tools_nfs, overwrite_policy_preserves_or_truncates_existing_file)
{
    ASSERT_TRUE(utils::test::prepare_test_tmp_dir("dsn.tools.nfs.overwrite"));
    const auto source = create_export_source("nfs_overwrite");
    const std::string destination =
        utils::test::test_tmp_path("dsn.tools.nfs.overwrite", "destination");
    ASSERT_TRUE(utils::filesystem::create_directory(destination));

    const std::string file_name = "data";
    write_file(utils::filesystem::path_combine(source, file_name), "new");
    write_file(utils::filesystem::path_combine(destination, file_name), "old-content");

    const rpc_address remote("127.0.0.1", 20101);
    EXPECT_EQ(ERR_FILE_OPERATION_FAILED,
              copy_remote_files(remote, source, {file_name}, destination, false));
    EXPECT_EQ("old-content",
              read_file(utils::filesystem::path_combine(destination, file_name)));

    EXPECT_EQ(ERR_OK, copy_remote_files(remote, source, {file_name}, destination, true));
    EXPECT_EQ("new", read_file(utils::filesystem::path_combine(destination, file_name)));
}

TEST(tools_nfs, directory_listing_uses_export_relative_names)
{
    ASSERT_TRUE(utils::test::prepare_test_tmp_dir("dsn.tools.nfs.relative_names"));
    const auto source = create_export_source("nfs_relative_names");
    const auto subfolder = utils::filesystem::path_combine(source, "target");
#if !defined(_WIN32)
    const auto link = utils::filesystem::path_combine(source, "link");
    ASSERT_EQ(0, ::symlink("target", link.c_str()));
#endif
    ASSERT_TRUE(utils::filesystem::create_directory(subfolder));
    write_file(utils::filesystem::path_combine(subfolder, "notes"), "fixture");
    const auto destination = utils::test::test_tmp_path("dsn.tools.nfs.relative_names", "destination");
    EXPECT_EQ(ERR_OK, copy_remote_directory(
                          rpc_address("127.0.0.1", 20101), "nfs_relative_names", destination));
#if !defined(_WIN32)
    EXPECT_EQ(0, ::unlink(link.c_str()));
    EXPECT_FALSE(utils::filesystem::path_exists(utils::filesystem::path_combine(destination, "link")));
#endif
    EXPECT_EQ("fixture", read_file(utils::filesystem::path_combine(destination, "target/notes")));
}

TEST(tools_nfs, rejects_file_names_outside_the_export_selection)
{
    ASSERT_TRUE(utils::test::prepare_test_tmp_dir("dsn.tools.nfs.invalid_file"));
    const auto source = create_export_source("nfs_invalid_file");
    write_file(utils::filesystem::path_combine(source, "notes"), "fixture");
    std::string absolute_file;
    ASSERT_TRUE(utils::filesystem::get_absolute_path(
        utils::filesystem::path_combine(source, "notes"), absolute_file));
    const auto destination = utils::test::test_tmp_path("dsn.tools.nfs.invalid_file", "destination");
    EXPECT_EQ(ERR_INVALID_PARAMETERS,
              copy_remote_files(rpc_address("127.0.0.1", 20101),
                                source, {absolute_file}, destination, false));
}

TEST(tools_nfs, rejects_sources_outside_the_configured_export)
{
    ASSERT_TRUE(utils::test::prepare_test_tmp_dir("dsn.tools.nfs.outside"));
    const auto directory = utils::test::test_tmp_dir("dsn.tools.nfs.outside");
    write_file(utils::filesystem::path_combine(directory, "notes"), "fixture");
    std::string absolute;
    ASSERT_TRUE(utils::filesystem::get_absolute_path(directory, absolute));
    const auto destination = utils::filesystem::path_combine(directory, "destination");
    EXPECT_EQ(ERR_INVALID_PARAMETERS,
              copy_remote_directory(rpc_address("127.0.0.1", 20101), absolute, destination));
    EXPECT_FALSE(utils::filesystem::directory_exists(destination));

#if !defined(_WIN32)
    const auto source = create_export_source("nfs_links");
    const auto link = utils::filesystem::path_combine(source, "reference");
    ASSERT_EQ(0, ::symlink(absolute.c_str(), link.c_str()));
    EXPECT_EQ(ERR_INVALID_PARAMETERS,
              copy_remote_directory(rpc_address("127.0.0.1", 20101), link, destination));
    EXPECT_FALSE(utils::filesystem::directory_exists(destination));
    EXPECT_EQ(0, ::unlink(link.c_str()));
#endif
}

} // anonymous namespace
} // namespace service
} // namespace dsn
