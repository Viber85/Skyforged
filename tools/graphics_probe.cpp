// Standalone SDL2/Vulkan presentation probe; no guest code or assets.
#include <SDL.h>
#include <SDL_vulkan.h>
#include <vulkan/vulkan.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

static void check(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}
static void vkcheck(VkResult r, const char* where) {
    if (r != VK_SUCCESS && r != VK_SUBOPTIMAL_KHR)
        throw std::runtime_error(std::string(where) + ": VkResult " + std::to_string(r));
}
static constexpr int frames = 6;
static const unsigned char colors[3][3] = {{225,35,45},{35,205,85},{35,90,235}};
static void hold() {
    auto end = SDL_GetTicks64() + 1200;
    while (SDL_GetTicks64() < end) {
        SDL_Event e;
        while (SDL_PollEvent(&e))
            if (e.type == SDL_QUIT || (e.type == SDL_KEYDOWN && e.key.keysym.sym == SDLK_ESCAPE))
                throw std::runtime_error("Window closed by user");
        SDL_Delay(10);
    }
}
static void frame(int i) {
    std::printf("FRAME %d/%d\n", i+1, frames);
    std::fflush(stdout);
}
static void sdl_test(SDL_Window* w) {
    for (int i=0; i<frames; ++i) {
        SDL_Surface* s = SDL_GetWindowSurface(w);
        check(s != nullptr, SDL_GetError());
        auto c = colors[i%3];
        check(SDL_FillRect(s, nullptr, SDL_MapRGB(s->format,c[0],c[1],c[2])) == 0,SDL_GetError());
        check(SDL_UpdateWindowSurface(w) == 0,SDL_GetError());
        frame(i);
        hold();
    }
}
static void vulkan_test(SDL_Window* w) {
    unsigned n=0;
    check(SDL_Vulkan_GetInstanceExtensions(w,&n,nullptr), SDL_GetError());
    std::vector<const char*> extensions(n);
    check(SDL_Vulkan_GetInstanceExtensions(w,&n,extensions.data()),SDL_GetError());
    VkInstanceCreateInfo ici{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    ici.enabledExtensionCount=n; ici.ppEnabledExtensionNames=extensions.data();
    VkInstance instance{};
    vkcheck(vkCreateInstance(&ici,nullptr,&instance),"instance");
    VkSurfaceKHR surface{};
    check(SDL_Vulkan_CreateSurface(w,instance,&surface),SDL_GetError());
    std::printf("SURFACE OK\n");
    uint32_t nd=0;
    vkcheck(vkEnumeratePhysicalDevices(instance,&nd,nullptr),"enumerate devices");
    std::vector<VkPhysicalDevice> devices(nd);
    vkcheck(vkEnumeratePhysicalDevices(instance,&nd,devices.data()),"enumerate devices");
    VkPhysicalDevice gpu{}; uint32_t family=0; int best=-1;
    for(auto d:devices) {
        VkPhysicalDeviceProperties props{}; vkGetPhysicalDeviceProperties(d,&props);
        uint32_t nq=0; vkGetPhysicalDeviceQueueFamilyProperties(d,&nq,nullptr);
        std::vector<VkQueueFamilyProperties> qs(nq);
        vkGetPhysicalDeviceQueueFamilyProperties(d,&nq,qs.data());
        uint32_t ne=0; vkcheck(vkEnumerateDeviceExtensionProperties(d,nullptr,&ne,nullptr),"device extensions");
        std::vector<VkExtensionProperties> ex(ne);
        vkcheck(vkEnumerateDeviceExtensionProperties(d,nullptr,&ne,ex.data()),"device extensions");
        if(std::none_of(ex.begin(),ex.end(),[](auto& e){return std::strcmp(e.extensionName,VK_KHR_SWAPCHAIN_EXTENSION_NAME)==0;})) continue;
        for(uint32_t q=0;q<nq;++q) {
            VkBool32 support=0; vkcheck(vkGetPhysicalDeviceSurfaceSupportKHR(d,q,surface,&support),"surface support");
            int score=props.deviceType==VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU?3:props.deviceType==VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU?2:props.deviceType==VK_PHYSICAL_DEVICE_TYPE_CPU?0:1;
            if(support && qs[q].queueCount && (qs[q].queueFlags&VK_QUEUE_GRAPHICS_BIT) && score>best) {gpu=d;family=q;best=score;}
        }
    }
    check(gpu!=VK_NULL_HANDLE,"No graphics/present queue supporting swapchain");
    VkPhysicalDeviceProperties props{}; vkGetPhysicalDeviceProperties(gpu,&props);
    std::printf("GPU %s (type %u)\n",props.deviceName,unsigned(props.deviceType));
    float priority=1;
    VkDeviceQueueCreateInfo qci{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    qci.queueFamilyIndex=family;qci.queueCount=1;qci.pQueuePriorities=&priority;
    const char* ext=VK_KHR_SWAPCHAIN_EXTENSION_NAME;
    VkDeviceCreateInfo dci{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    dci.queueCreateInfoCount=1;dci.pQueueCreateInfos=&qci;dci.enabledExtensionCount=1;dci.ppEnabledExtensionNames=&ext;
    VkDevice device{}; vkcheck(vkCreateDevice(gpu,&dci,nullptr,&device),"device");
    VkQueue queue{};vkGetDeviceQueue(device,family,0,&queue);
    VkSurfaceCapabilitiesKHR caps{};vkcheck(vkGetPhysicalDeviceSurfaceCapabilitiesKHR(gpu,surface,&caps),"surface capabilities");
    check(caps.supportedUsageFlags&VK_IMAGE_USAGE_TRANSFER_DST_BIT,"Swapchain transfer destination unsupported");
    uint32_t nf=0;vkcheck(vkGetPhysicalDeviceSurfaceFormatsKHR(gpu,surface,&nf,nullptr),"surface formats");
    check(nf>0,"No surface format");
    std::vector<VkSurfaceFormatKHR> formats(nf);
    vkcheck(vkGetPhysicalDeviceSurfaceFormatsKHR(gpu,surface,&nf,formats.data()),"surface formats");
    VkSurfaceFormatKHR format=formats[0];
    if(format.format==VK_FORMAT_UNDEFINED) format.format=VK_FORMAT_B8G8R8A8_UNORM;
    for(auto f:formats) if(f.format==VK_FORMAT_B8G8R8A8_UNORM||f.format==VK_FORMAT_R8G8B8A8_UNORM){format=f;break;}
    VkExtent2D extent=caps.currentExtent;
    if(extent.width==UINT32_MAX) {
        int dw=0,dh=0;SDL_Vulkan_GetDrawableSize(w,&dw,&dh);
        extent.width=std::clamp(uint32_t(std::max(dw,1)),caps.minImageExtent.width,caps.maxImageExtent.width);
        extent.height=std::clamp(uint32_t(std::max(dh,1)),caps.minImageExtent.height,caps.maxImageExtent.height);
    }
    check(extent.width&&extent.height,"Zero window extent");
    VkSwapchainCreateInfoKHR sci{VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR};
    sci.surface=surface;sci.minImageCount=caps.minImageCount+1;
    if(caps.maxImageCount) sci.minImageCount=std::min(sci.minImageCount,caps.maxImageCount);
    sci.imageFormat=format.format;sci.imageColorSpace=format.colorSpace;sci.imageExtent=extent;
    sci.imageArrayLayers=1;sci.imageUsage=VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    sci.imageSharingMode=VK_SHARING_MODE_EXCLUSIVE;sci.preTransform=caps.currentTransform;
    for(auto alpha:{VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR,VK_COMPOSITE_ALPHA_PRE_MULTIPLIED_BIT_KHR,VK_COMPOSITE_ALPHA_POST_MULTIPLIED_BIT_KHR,VK_COMPOSITE_ALPHA_INHERIT_BIT_KHR})
        if(caps.supportedCompositeAlpha&alpha){sci.compositeAlpha=alpha;break;}
    sci.presentMode=VK_PRESENT_MODE_FIFO_KHR;sci.clipped=VK_TRUE;
    VkSwapchainKHR swap{};vkcheck(vkCreateSwapchainKHR(device,&sci,nullptr,&swap),"swapchain");
    uint32_t ni=0;vkcheck(vkGetSwapchainImagesKHR(device,swap,&ni,nullptr),"swapchain images");
    std::vector<VkImage> images(ni);vkcheck(vkGetSwapchainImagesKHR(device,swap,&ni,images.data()),"swapchain images");
    std::printf("SWAPCHAIN %ux%u images=%u\n",extent.width,extent.height,ni);
    VkCommandPoolCreateInfo pci{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};pci.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;pci.queueFamilyIndex=family;
    VkCommandPool pool{};vkcheck(vkCreateCommandPool(device,&pci,nullptr,&pool),"command pool");
    VkCommandBufferAllocateInfo ai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};ai.commandPool=pool;ai.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;ai.commandBufferCount=1;
    VkCommandBuffer cmd{};vkcheck(vkAllocateCommandBuffers(device,&ai,&cmd),"command buffer");
    VkSemaphoreCreateInfo si{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    VkSemaphore acquired{},rendered{};vkcheck(vkCreateSemaphore(device,&si,nullptr,&acquired),"acquire semaphore");
    // Present semaphore per swapchain image: reacquiring that image proves prior present wait completed.
    std::vector<VkSemaphore> done(ni);
    for(auto& sem:done)vkcheck(vkCreateSemaphore(device,&si,nullptr,&sem),"present semaphore");
    for(int i=0;i<frames;++i) {
        uint32_t idx=0;vkcheck(vkAcquireNextImageKHR(device,swap,5000000000ULL,acquired,VK_NULL_HANDLE,&idx),"acquire");
        rendered=done.at(idx);
        vkcheck(vkResetCommandBuffer(cmd,0),"reset command buffer");
        VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};bi.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        vkcheck(vkBeginCommandBuffer(cmd,&bi),"begin command");
        VkImageMemoryBarrier barrier{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        barrier.oldLayout=VK_IMAGE_LAYOUT_UNDEFINED;barrier.newLayout=VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
        barrier.srcQueueFamilyIndex=barrier.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
        barrier.image=images.at(idx);barrier.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
        barrier.dstAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,nullptr,0,nullptr,1,&barrier);
        auto c=colors[i%3];VkClearColorValue clear{};clear.float32[0]=c[0]/255.f;clear.float32[1]=c[1]/255.f;clear.float32[2]=c[2]/255.f;clear.float32[3]=1;
        vkCmdClearColorImage(cmd,barrier.image,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,&clear,1,&barrier.subresourceRange);
        barrier.oldLayout=VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;barrier.newLayout=VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;
        barrier.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;barrier.dstAccessMask=0;
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,0,0,nullptr,0,nullptr,1,&barrier);
        vkcheck(vkEndCommandBuffer(cmd),"end command");
        VkPipelineStageFlags stage=VK_PIPELINE_STAGE_TRANSFER_BIT;
        VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};submit.waitSemaphoreCount=1;submit.pWaitSemaphores=&acquired;submit.pWaitDstStageMask=&stage;
        submit.commandBufferCount=1;submit.pCommandBuffers=&cmd;submit.signalSemaphoreCount=1;submit.pSignalSemaphores=&rendered;
        vkcheck(vkQueueSubmit(queue,1,&submit,VK_NULL_HANDLE),"submit");
        VkPresentInfoKHR present{VK_STRUCTURE_TYPE_PRESENT_INFO_KHR};present.waitSemaphoreCount=1;present.pWaitSemaphores=&rendered;present.swapchainCount=1;present.pSwapchains=&swap;present.pImageIndices=&idx;
        vkcheck(vkQueuePresentKHR(queue,&present),"present");vkcheck(vkQueueWaitIdle(queue),"queue idle");
        frame(i);hold();
    }
    vkcheck(vkDeviceWaitIdle(device),"device idle");
    for(auto sem:done)vkDestroySemaphore(device,sem,nullptr);
    vkDestroySemaphore(device,acquired,nullptr);vkDestroyCommandPool(device,pool,nullptr);
    vkDestroySwapchainKHR(device,swap,nullptr);vkDestroyDevice(device,nullptr);
    vkDestroySurfaceKHR(instance,surface,nullptr);vkDestroyInstance(instance,nullptr);
}
int main(int argc,char** argv) {
    std::setvbuf(stdout,nullptr,_IOLBF,0);
    if(argc!=2 || (std::strcmp(argv[1],"sdl")&&std::strcmp(argv[1],"vulkan")))return 2;
    bool vk=std::strcmp(argv[1],"vulkan")==0;
    try {
        check(SDL_Init(SDL_INIT_VIDEO)==0,SDL_GetError());
        std::printf("DRIVER %s\n",SDL_GetCurrentVideoDriver());
        SDL_Window* w=SDL_CreateWindow(vk?"Skyforged Vulkan output test":"Skyforged SDL output test",SDL_WINDOWPOS_CENTERED,SDL_WINDOWPOS_CENTERED,640,360,SDL_WINDOW_SHOWN|(vk?SDL_WINDOW_VULKAN:0));
        check(w!=nullptr,SDL_GetError());
        SDL_ShowWindow(w);SDL_RaiseWindow(w);SDL_PumpEvents();
        std::printf("WINDOW flags=0x%x\n",unsigned(SDL_GetWindowFlags(w)));
        if(vk)vulkan_test(w);else sdl_test(w);
        SDL_DestroyWindow(w);SDL_Quit();
        std::puts("PROBE COMPLETE");return 0;
    } catch(const std::exception& e) {std::fprintf(stderr,"ERROR %s\n",e.what());return 1;}
}
