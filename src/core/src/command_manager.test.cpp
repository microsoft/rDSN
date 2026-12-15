/*
 * The MIT License (MIT)
 *
 * Copyright (c) 2015 Microsoft Corporation
 * 
 * -=- Robust Distributed System Nucleus (rDSN) -=- 
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in
 * all copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
 * THE SOFTWARE.
 */

/*
 * Description:
 *     Unit-test for command_manager.
 *
 * Revision history:
 *     Nov., 2015, @qinzuoyan (Zuoyan Qin), first version
 *     xxxx-xx-xx, author, fix bug about xxx
 */

# include "../../tools/cli/cli.client.h"
# include <dsn/tool-api/command.h>
# include <gtest/gtest.h>
# include <tuple>
# include <chrono>

using namespace ::dsn;

namespace
{

void noop_cli_handler(void*, int, const char**, dsn_cli_reply*) {}

void noop_cli_free(dsn_cli_reply) {}

} // anonymous namespace

void command_manager_module_init()
{
    register_command("test-cmd",
        "test-cmd - just for command_manager unit-test",
        "test-cmd arg1 arg2 ...",
        [](const safe_vector<safe_string>& args)
        {
            safe_sstream ss;
            ss << "test-cmd response: [";
            for (size_t i = 0; i < args.size(); ++i)
            {
                if (i != 0)
                  ss << " ";
                ss << args[i];
            }
            ss << "]";
            return ss.str();
        }
    );
}

TEST(core, dsn_cli_invalid_parameters)
{
    ASSERT_EQ(nullptr, dsn_cli_run(nullptr));
    ASSERT_EQ(nullptr, dsn_cli_run(""));
    dsn_cli_free(nullptr);

    ASSERT_EQ(nullptr, dsn_cli_register("invalid-cli",
                                        "help",
                                        "help",
                                        nullptr,
                                        nullptr,
                                        noop_cli_free));
    ASSERT_EQ(nullptr, dsn_cli_register("invalid-cli",
                                        "help",
                                        "help",
                                        nullptr,
                                        noop_cli_handler,
                                        nullptr));
    ASSERT_EQ(nullptr, dsn_cli_register(nullptr,
                                        "help",
                                        "help",
                                        nullptr,
                                        noop_cli_handler,
                                        noop_cli_free));
    ASSERT_EQ(nullptr, dsn_cli_register("",
                                        "help",
                                        "help",
                                        nullptr,
                                        noop_cli_handler,
                                        noop_cli_free));
    ASSERT_EQ(nullptr, dsn_cli_register("invalid-cli",
                                        nullptr,
                                        "help",
                                        nullptr,
                                        noop_cli_handler,
                                        noop_cli_free));
    ASSERT_EQ(nullptr, dsn_cli_register("invalid-cli",
                                        "help",
                                        nullptr,
                                        nullptr,
                                        noop_cli_handler,
                                        noop_cli_free));

    ASSERT_EQ(nullptr, dsn_cli_app_register(nullptr,
                                            "help",
                                            "help",
                                            nullptr,
                                            noop_cli_handler,
                                            noop_cli_free));
    ASSERT_EQ(nullptr, dsn_cli_app_register("",
                                            "help",
                                            "help",
                                            nullptr,
                                            noop_cli_handler,
                                            noop_cli_free));
    ASSERT_EQ(nullptr, dsn_cli_app_register("invalid-cli",
                                            nullptr,
                                            "help",
                                            nullptr,
                                            noop_cli_handler,
                                            noop_cli_free));
}

TEST(core, command_manager)
{
    cli_client cli(rpc_address("localhost", 20101));

    error_code err;
    std::string result;
    command rcmd;

    rcmd.cmd = "help";
    rcmd.arguments.clear();
    result.clear();
    std::tie(err, result) = cli.call_sync(rcmd, std::chrono::seconds(10));
    ASSERT_EQ(ERR_OK, err);

    rcmd.cmd = "help";
    rcmd.arguments.clear();
    rcmd.arguments.push_back("engine");
    result.clear();
    std::tie(err, result) = cli.call_sync(rcmd, std::chrono::seconds(10));
    ASSERT_EQ(ERR_OK, err);

    rcmd.cmd = "help";
    rcmd.arguments.clear();
    rcmd.arguments.push_back("unexist-cmd");
    result.clear();
    std::tie(err, result) = cli.call_sync(rcmd, std::chrono::seconds(10));
    ASSERT_EQ(ERR_OK, err);
    ASSERT_EQ("cannot find command 'unexist-cmd'", result);

    rcmd.cmd = "engine";
    rcmd.arguments.clear();
    result.clear();
    std::tie(err, result) = cli.call_sync(rcmd, std::chrono::seconds(10));
    ASSERT_EQ(ERR_OK, err);

    rcmd.cmd = "task-code";
    rcmd.arguments.clear();
    result.clear();
    std::tie(err, result) = cli.call_sync(rcmd, std::chrono::seconds(10));
    ASSERT_EQ(ERR_OK, err);

    rcmd.cmd = "test-cmd";
    rcmd.arguments.clear();
    rcmd.arguments.push_back("this");
    rcmd.arguments.push_back("is");
    rcmd.arguments.push_back("test");
    rcmd.arguments.push_back("argument");
    result.clear();
    std::tie(err, result) = cli.call_sync(rcmd, std::chrono::seconds(10));
    ASSERT_EQ(ERR_OK, err);
    ASSERT_EQ("test-cmd response: [this is test argument]", result);

    rcmd.cmd = "unexist-cmd";
    rcmd.arguments.clear();
    rcmd.arguments.push_back("arg1");
    rcmd.arguments.push_back("arg2");
    result.clear();
    std::tie(err, result) = cli.call_sync(rcmd, std::chrono::seconds(10));
    ASSERT_EQ(ERR_OK, err);
    ASSERT_EQ("unknown command 'unexist-cmd'", result);

    rcmd.cmd = "help";
    rcmd.arguments.clear();
    rpc_address addr("localhost", 20109);
    result.clear();
    std::tie(err, result) = cli.call_sync(rcmd, std::chrono::seconds(10), 0, 0, addr);
    ASSERT_TRUE(err == ERR_TIMEOUT || err == ERR_NETWORK_FAILURE);
}

TEST(core, config_dump_is_local_only)
{
    safe_string local_output;
    ASSERT_TRUE(run_command("config-dump", local_output));
    EXPECT_NE(safe_string::npos, local_output.find("[core]"));

    cli_client cli(rpc_address("localhost", 20101));
    command request;
    request.cmd = "config-dump";
    error_code err;
    std::string output;
    std::tie(err, output) = cli.call_sync(request, std::chrono::seconds(2));
    ASSERT_EQ(ERR_OK, err);
    EXPECT_EQ("command is available only on the local CLI", output);

    request.cmd = "repeat";
    std::tie(err, output) = cli.call_sync(request, std::chrono::seconds(2));
    ASSERT_EQ(ERR_OK, err);
    EXPECT_EQ("command is available only on the local CLI", output);
}
